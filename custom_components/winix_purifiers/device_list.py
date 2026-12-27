"""Keeps the purifier list current after startup."""

from __future__ import annotations

from collections.abc import Callable, Coroutine, Mapping
from datetime import datetime, timedelta
from typing import Any, Protocol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .api import WinixDevice
from .const import DOMAIN, LOGGER
from .coordinator import WinixDeviceCoordinator
from .status.timer import Timer

NOT_PURIFIER_GROUPS = ("deh", "acn")


def is_purifier(device: WinixDevice) -> bool:
    return not device.product_group.lower().startswith(NOT_PURIFIER_GROUPS)


def only_purifiers(devices: list[WinixDevice]) -> list[WinixDevice]:
    return [device for device in devices if is_purifier(device)]


class DeviceSource(Protocol):
    async def get_devices(self) -> list[WinixDevice]: ...


class AccountChanges:
    """What the live connection saw that the purifier list does not explain yet.

    Asks for the list to be read again, at most once per cooldown.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, cooldown: timedelta) -> None:
        self._hass = hass
        self._entry = entry
        self._cooldown = cooldown
        self._cooling = Timer(hass)
        self._asked_while_cooling = False
        self._refresh: Callable[[], Coroutine[Any, Any, None]] | None = None
        self._unknown: set[str] = set()
        self._ignored: set[str] = set()
        self._unregistered: set[str] = set()
        entry.async_on_unload(self._cooling.cancel)

    def serve(self, refresh: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Requests made before this are dropped."""
        self._refresh = refresh

    def unknown(self, device_id: str) -> None:
        """A report came from a purifier that is not on the list."""
        if device_id in self._ignored:
            return
        self._unknown.add(device_id)
        self._request()

    def unregistered(self, device_id: str) -> None:
        """Winix answered that a purifier on the list is not registered."""
        if device_id in self._unregistered:
            return
        self._unregistered.add(device_id)
        self._request()

    def is_unregistered(self, device_id: str) -> bool:
        return device_id in self._unregistered

    def explained(self) -> None:
        """Call when the list was read and nothing changed.

        A reporter the list still lacks, like a dehumidifier, is left to the regular refresh.
        """
        self._ignored |= self._unknown
        self._unknown.clear()

    def _request(self) -> None:
        if not self._refresh:
            return
        if self._cooling.pending:
            self._asked_while_cooling = True
            return
        self._run()

    def _run(self) -> None:
        if not self._refresh:
            return
        self._asked_while_cooling = False
        self._cooling.start(self._cooldown.total_seconds(), self._cooled)
        self._entry.async_create_background_task(
            self._hass, self._refresh(), "winix purifier list refresh"
        )

    def _cooled(self) -> None:
        if self._asked_while_cooling:
            self._run()


class DeviceListRefresher:
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        source: DeviceSource,
        coordinators: Mapping[str, WinixDeviceCoordinator],
        changes: AccountChanges,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._source = source
        self._coordinators = coordinators
        self._changes = changes

    async def refresh(self, _now: datetime | None = None) -> None:
        try:
            devices = only_purifiers(await self._source.get_devices())
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Could not refresh the purifier list (%s: %s)", type(err).__name__, err)
            return

        # An empty list is more likely Winix failing than every purifier being removed.
        if not devices:
            LOGGER.debug("Winix listed no purifiers, keeping the ones already known")
            return

        listed = {device.device_id: device for device in devices}
        added = listed.keys() - self._coordinators.keys()
        # Missing from the list is not enough: Winix has to say so for the purifier itself.
        gone = [
            coordinator
            for device_id, coordinator in self._coordinators.items()
            if device_id not in listed and self._changes.is_unregistered(device_id)
        ]
        if added or gone:
            self._remove(gone, devices)
            LOGGER.info("The purifiers on the Winix account changed, reloading")
            self._hass.config_entries.async_schedule_reload(self._entry.entry_id)
            return

        self._changes.explained()
        for device_id, device in listed.items():
            if self._coordinators[device_id].update_info(device):
                self._update_registry(device)

    def _remove(self, gone: list[WinixDeviceCoordinator], devices: list[WinixDevice]) -> None:
        registry = dr.async_get(self._hass)
        # A purifier paired again comes back under a new id and keeps its device.
        listed = {device.mac.lower() for device in devices}
        for coordinator in gone:
            mac = coordinator.data.info.mac.lower()
            known = self._known(registry, mac)
            if mac in listed or known is None:
                continue
            LOGGER.info("%s is no longer on the Winix account, removing it", known.name)
            registry.async_update_device(known.id, remove_config_entry_id=self._entry.entry_id)

    def _update_registry(self, device: WinixDevice) -> None:
        registry = dr.async_get(self._hass)
        known = self._known(registry, device.mac.lower())
        if known is None:
            return
        registry.async_update_device(
            known.id,
            name=device.device_alias,
            model=device.model_name,
            sw_version=device.mcu_ver,
        )

    def _known(self, registry: dr.DeviceRegistry, mac: str) -> dr.DeviceEntry | None:
        devices = dr.async_entries_for_config_entry(registry, self._entry.entry_id)
        return next((known for known in devices if (DOMAIN, mac) in known.identifiers), None)
