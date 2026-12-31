"""Per-device state and commands for Winix Purifiers."""

from __future__ import annotations

import logging
from collections.abc import Callable, Coroutine, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import (
    Airflow,
    DeviceStatus,
    Mode,
    ModelCapabilities,
    Plasmawave,
    Power,
    RateLimitError,
    UpstreamUnavailableError,
    WinixApiError,
    WinixDevice,
    WinixDeviceClient,
)
from .catalog import ModelCatalog
from .const import DOMAIN
from .control_loop import ControlLoop, ControlSettings, NotAppliedError
from .persistent_child_lock import LOCKED, LockedPurifier, PersistentLock
from .settings_hold import HeldPurifier, Hold
from .status import StatusReport, StatusSource
from .update_mode import UpdateMode

_LOGGER = logging.getLogger(__name__)

CONTROL_SETTINGS = ControlSettings()

_SENDERS: dict[str, Callable[[WinixDeviceClient, Any], Coroutine[Any, Any, None]]] = {
    "power": WinixDeviceClient.set_power,
    "mode": WinixDeviceClient.set_mode,
    "airflow": WinixDeviceClient.set_airflow,
    "plasmawave": WinixDeviceClient.set_plasmawave,
    "child_lock": WinixDeviceClient.set_child_lock,
    "pollution_lamp": WinixDeviceClient.set_pollution_lamp,
    "uv": WinixDeviceClient.set_uv,
    "brightness": WinixDeviceClient.set_brightness,
    "timer": lambda client, value: client.set_timer(str(value)),
}


@dataclass
class WinixDeviceData:
    """Runtime state for a single Winix device."""

    info: WinixDevice
    # What was asked for until the purifier reports it, then what it reports.
    status: DeviceStatus
    capabilities: ModelCapabilities
    client: WinixDeviceClient
    catalog: ModelCatalog
    reachable: bool | None = None
    # What Winix gave as the reason while the purifier is not reachable, if it gave one.
    disconnect_reason: str | None = None
    has_received_data: bool = False


HoldFactory = Callable[[HeldPurifier], Hold]
PersistentLockFactory = Callable[[LockedPurifier], PersistentLock]


class WinixDeviceCoordinator(DataUpdateCoordinator[WinixDeviceData]):
    """Holds one device's state as its status source reports it, and sends its commands."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_data: WinixDeviceData,
        source: StatusSource,
        updates: UpdateMode,
        create_hold: HoldFactory,
        create_persistent_lock: PersistentLockFactory,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{device_data.info.device_alias}_state",
        )
        self._source = source
        self.updates = updates
        self._reported = replace(device_data.status)
        self._controls = ControlLoop(self, self, CONTROL_SETTINGS)
        entry.async_on_unload(self._controls.stop)
        # Set before the first report so entities can be built even if none arrives.
        self.data = device_data
        self._put_back_listeners: list[Callable[[Mapping[str, Any]], None]] = []
        self.hold = create_hold(
            _HeldPurifier(self._reported_settings, self._controls.busy, self._restore)
        )
        entry.async_on_unload(self.hold.stop)
        self.persistent_lock = create_persistent_lock(
            _LockedPurifier(self._reported_settings, self._controls.busy, self._lock_again)
        )

    @property
    def offers_virtual_child_lock(self) -> bool:
        """Only where the purifier is known to have no child lock of its own."""
        caps = self.data.capabilities
        return bool(caps.available_attributes) and not caps.has_child_lock

    def on_put_back(self, listener: Callable[[Mapping[str, Any]], None]) -> Callable[[], None]:
        """Calls the listener with what the virtual child lock is putting back."""
        self._put_back_listeners.append(listener)
        return lambda: self._put_back_listeners.remove(listener)

    @property
    def device_id(self) -> str:
        return self.data.info.device_id

    @callback
    def on_status(self, report: StatusReport) -> None:
        data = self.data
        fields = data.client.parse_status_fields(report.attributes)
        for name, value in fields.items():
            setattr(self._reported, name, value)

        data.reachable = True
        data.disconnect_reason = None
        if report.complete:
            data.has_received_data = True
            if not data.capabilities.available_attributes:
                data.capabilities.available_attributes = set(report.attributes)

        self.changed()
        self._controls.reported(fields)
        self.hold.reported()
        self.persistent_lock.reported()

    @callback
    def on_reachable(self, reachable: bool, reason: str | None = None) -> None:
        # A source that only notices the silence must not erase the reason Winix gave.
        reason = None if reachable else reason or self.data.disconnect_reason
        if reachable == self.data.reachable and reason == self.data.disconnect_reason:
            return
        self.data.reachable = reachable
        self.data.disconnect_reason = reason
        if not reachable:
            self.persistent_lock.reported()
        self.async_update_listeners()

    @callback
    def update_info(self, info: WinixDevice) -> bool:
        """Returns whether anything changed."""
        if info == self.data.info:
            return False
        self.data.info = info
        self.async_update_listeners()
        return True

    async def _async_update_data(self) -> WinixDeviceData:
        self._source.refresh(self.device_id)
        return self.data

    async def async_want(self, changes: Mapping[str, Any], drop: Iterable[str] = ()) -> None:
        """Ask the purifier to end up with these values, dropping earlier asks for `drop`.

        Shown at once. Returns when the commands are out, raises if they could not be applied.
        """
        name = self.data.info.device_alias
        self.hold.asked(changes)
        self.persistent_lock.asked(changes)
        try:
            await self._controls.want(changes, drop)
        except WinixApiError as err:
            raise HomeAssistantError(_command_error(name, err)) from err
        except NotAppliedError as err:
            raise HomeAssistantError(f"{name} did not take the change, try again") from err

    # Purifier and ControlListener, for the control loop

    def reported(self) -> Mapping[str, Any]:
        return vars(self._reported)

    async def send(self, control: str, value: Any) -> None:
        await _SENDERS[control](self.data.client, value)

    def assume(self, control: str, value: Any) -> None:
        for name, assumed in {control: value, **_side_effects(control, value)}.items():
            setattr(self._reported, name, assumed)

    @callback
    def changed(self) -> None:
        self.data.status = replace(self._reported, **self._controls.wanted())
        self.async_set_updated_data(self.data)

    @callback
    def check(self) -> None:
        self._source.refresh(self.device_id)

    @callback
    def settled(self, refused: Sequence[str], failed: bool) -> None:
        self.hold.settled(refused)
        self.persistent_lock.settled(failed)

    # For the hold and the persistent child lock

    def _reported_settings(self) -> Mapping[str, Any] | None:
        if not self.data.has_received_data or not self.data.reachable:
            return None
        return vars(self._reported)

    def _restore(self, changes: Mapping[str, Any]) -> None:
        for listener in list(self._put_back_listeners):
            listener(changes)
        self._put_back(changes, "virtual child lock could not put settings back")

    def _lock_again(self) -> None:
        self._put_back({"child_lock": LOCKED}, "persistent child lock could not lock it again")

    def _put_back(self, changes: Mapping[str, Any], failure: str) -> None:
        self.config_entry.async_create_background_task(
            self.hass, self._send_put_back(changes, failure), f"{DOMAIN} put back"
        )

    async def _send_put_back(self, changes: Mapping[str, Any], failure: str) -> None:
        try:
            await self._controls.want(changes)
        except (WinixApiError, NotAppliedError) as err:
            _LOGGER.warning("%s: %s: %s", self.data.info.device_alias, failure, err)


@dataclass(frozen=True)
class _HeldPurifier:
    current: Callable[[], Mapping[str, Any] | None]
    busy: Callable[[], bool]
    want: Callable[[Mapping[str, Any]], None]


@dataclass(frozen=True)
class _LockedPurifier:
    current: Callable[[], Mapping[str, Any] | None]
    busy: Callable[[], bool]
    lock: Callable[[], None]


# What a purifier changes on its own after a command, observed from device testing.
def _side_effects(control: str, value: Any) -> dict[str, Any]:
    if control == "power":
        if value == Power.OFF:
            return {"mode": Mode.AUTO, "plasmawave": Plasmawave.OFF}
        return {"plasmawave": Plasmawave.ON}
    if control == "mode" and value == Mode.AUTO:
        return {"airflow": Airflow.LOW}
    if control == "airflow" and value == Airflow.SLEEP:
        return {"plasmawave": Plasmawave.OFF}
    return {}


def _command_error(name: str, err: WinixApiError) -> str:
    if isinstance(err, RateLimitError):
        return f"Winix is rate limiting requests for {name}, try again in a minute"
    if isinstance(err, UpstreamUnavailableError):
        return f"Winix didn't respond to the command for {name}, try again"
    return f"Winix rejected the command for {name}: {err}"
