"""Per-device state and commands for Winix Purifiers."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, replace
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import (
    DeviceStatus,
    ModelCapabilities,
    RateLimitError,
    UpstreamUnavailableError,
    WinixApiError,
    WinixDevice,
    WinixDeviceClient,
)
from .command_hold import CommandHold
from .const import COMMAND_SETTLE_SECONDS, DOMAIN
from .status import StatusReport, StatusSource

_LOGGER = logging.getLogger(__name__)


@dataclass
class WinixDeviceData:
    """Runtime state for a single Winix device."""

    info: WinixDevice
    status: DeviceStatus
    capabilities: ModelCapabilities
    client: WinixDeviceClient
    reachable: bool | None = None
    has_received_data: bool = False


class WinixDeviceCoordinator(DataUpdateCoordinator[WinixDeviceData]):
    """Holds one device's state as its status source reports it, and sends its commands."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_data: WinixDeviceData,
        source: StatusSource,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{device_data.info.device_alias}_state",
        )
        self._source = source
        self._lock = asyncio.Lock()
        self._hold = CommandHold(COMMAND_SETTLE_SECONDS)
        # Reports wait for in-flight commands so they never show a half-applied sequence.
        self._waiting_reports: list[StatusReport] = []
        # Set before the first report so entities can be built even if none arrives.
        self.data = device_data

    @property
    def device_id(self) -> str:
        return self.data.info.device_id

    @callback
    def on_status(self, report: StatusReport) -> None:
        if self._lock.locked():
            self._waiting_reports.append(report)
            return
        self._apply(report)
        self.async_set_updated_data(self.data)

    @callback
    def on_reachable(self, reachable: bool) -> None:
        if reachable == self.data.reachable:
            return
        self.data.reachable = reachable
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

    def _apply(self, report: StatusReport) -> None:
        data = self.data
        fields = data.client.parse_status_fields(report.attributes)
        for name, value in self._hold.accept(fields).items():
            setattr(data.status, name, value)

        data.reachable = True
        if not report.complete:
            return
        data.has_received_data = True
        if not data.capabilities.available_attributes:
            data.capabilities.available_attributes = set(report.attributes)

    @asynccontextmanager
    async def async_command(
        self, optimistic: Callable[[DeviceStatus], None]
    ) -> AsyncIterator[DeviceStatus]:
        """Run a sequence of device writes, showing `optimistic` while they run.

        Apply each write that succeeds to the yielded copy; it's what's shown afterward,
        so a failure partway shows what the device actually accepted.
        """
        async with self._lock:
            data = self.data
            before = replace(data.status)
            confirmed = replace(data.status)
            optimistic(data.status)
            self.async_set_updated_data(data)
            try:
                yield confirmed
            except WinixApiError as err:
                raise HomeAssistantError(_command_error(data.info.device_alias, err)) from err
            finally:
                data.status = confirmed
                self._hold.hold(_changes(before, confirmed))
                self._apply_waiting_reports()
                self.async_set_updated_data(data)
                self._source.refresh(self.device_id)

    async def async_send_command(
        self,
        command: Callable[[], Coroutine[Any, Any, None]],
        apply: Callable[[DeviceStatus], None],
    ) -> None:
        """Send a single write and apply its effect to the shown state."""
        async with self.async_command(apply) as confirmed:
            await command()
            apply(confirmed)

    def _apply_waiting_reports(self) -> None:
        reports, self._waiting_reports = self._waiting_reports, []
        for report in reports:
            self._apply(report)


def _changes(before: DeviceStatus, after: DeviceStatus) -> dict[str, Any]:
    previous = asdict(before)
    return {name: value for name, value in asdict(after).items() if value != previous[name]}


def _command_error(name: str, err: WinixApiError) -> str:
    if isinstance(err, RateLimitError):
        return f"Winix is rate limiting requests for {name}, try again in a minute"
    if isinstance(err, UpstreamUnavailableError):
        return f"Winix didn't respond to the command for {name}, try again"
    return f"Winix rejected the command for {name}: {err}"
