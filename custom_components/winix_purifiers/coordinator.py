"""Per-device data coordinator for Winix Purifiers."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    DeviceStatus,
    ModelCapabilities,
    NoDataError,
    RateLimitError,
    UpstreamUnavailableError,
    WinixApiError,
    WinixDevice,
    WinixDeviceClient,
)
from .const import (
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    RATE_LIMIT_MARGIN_SECONDS,
    RATE_LIMIT_PAUSE_SECONDS,
    UNREACHABLE_THRESHOLD,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class WinixDeviceData:
    """Runtime state for a single Winix device."""

    info: WinixDevice
    status: DeviceStatus
    capabilities: ModelCapabilities
    client: WinixDeviceClient
    connected: bool | None = None
    consecutive_failures: int = 0
    has_received_data: bool = False


class WinixDeviceCoordinator(DataUpdateCoordinator[WinixDeviceData]):
    """Coordinator that polls a single Winix device independently."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_data: WinixDeviceData,
        scan_interval: int = DEFAULT_SCAN_INTERVAL,
    ) -> None:
        name = device_data.info.device_alias
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{name}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self._device_data = device_data
        # Polls wait for in-flight commands so they never show a half-applied sequence.
        self._lock = asyncio.Lock()
        self._paused_until: datetime | None = None
        # Set before the first poll so entities can be built even if that poll fails.
        self.data = device_data

    @property
    def device_id(self) -> str:
        return self._device_data.info.device_id

    async def _async_update_data(self) -> WinixDeviceData:
        """Poll this device for current status."""
        data = self._device_data
        if remaining := self._pause_remaining():
            raise UpdateFailed(
                f"rate limited by Winix, retrying in {remaining:.0f}s", retry_after=remaining
            )

        try:
            async with self._lock:
                connected = await data.client.is_connected()
                if connected:
                    attrs = await data.client.get_raw_attributes()
                    data.status = data.client.parse_status(attrs)
                    if not data.capabilities.available_attributes:
                        data.capabilities.available_attributes = set(attrs)
        except RateLimitError as err:
            pause = (err.retry_after or RATE_LIMIT_PAUSE_SECONDS) + RATE_LIMIT_MARGIN_SECONDS
            self._paused_until = dt_util.utcnow() + timedelta(seconds=pause)
            raise UpdateFailed(f"rate limited by Winix: {err}", retry_after=pause) from err
        except (UpstreamUnavailableError, NoDataError) as err:
            # Winix-side hiccup: keep last-known state and stay available.
            raise UpdateFailed(f"Winix unavailable: {type(err).__name__}: {err}") from err
        except WinixApiError as err:
            data.consecutive_failures += 1
            raise UpdateFailed(str(err)) from err
        except Exception:
            data.consecutive_failures += 1
            raise

        data.consecutive_failures = 0
        self._set_connected(connected)
        if connected:
            data.has_received_data = True
        return data

    def _pause_remaining(self) -> float:
        if self._paused_until is None:
            return 0
        return max(0, (self._paused_until - dt_util.utcnow()).total_seconds())

    @callback
    def _async_refresh_finished(self) -> None:
        # HA skips listeners on repeat failures, but availability flips at the threshold.
        if self._device_data.consecutive_failures == UNREACHABLE_THRESHOLD:
            self.async_update_listeners()

    def _set_connected(self, connected: bool) -> None:
        data = self._device_data
        if connected == data.connected:
            return
        if not connected:
            _LOGGER.warning(
                "%s is not connected to Winix (unplugged or offline)", data.info.device_alias
            )
        elif data.connected is False:
            _LOGGER.info("%s reconnected to Winix", data.info.device_alias)
        data.connected = connected

    @asynccontextmanager
    async def async_command(
        self, optimistic: Callable[[DeviceStatus], None]
    ) -> AsyncIterator[DeviceStatus]:
        """Run a sequence of device writes, showing `optimistic` while they run.

        Apply each write that succeeds to the yielded copy; it's what's shown afterward,
        so a failure partway shows what the device actually accepted.
        """
        async with self._lock:
            data = self._device_data
            confirmed = replace(data.status)
            optimistic(data.status)
            self.async_set_updated_data(data)
            try:
                yield confirmed
            except WinixApiError as err:
                raise HomeAssistantError(_command_error(data.info.device_alias, err)) from err
            finally:
                data.status = confirmed
                self.async_set_updated_data(data)

    async def async_send_command(
        self,
        command: Callable[[], Coroutine[Any, Any, None]],
        apply: Callable[[DeviceStatus], None],
    ) -> None:
        """Send a single write and apply its effect to the shown state."""
        async with self.async_command(apply) as confirmed:
            await command()
            apply(confirmed)


def _command_error(name: str, err: WinixApiError) -> str:
    if isinstance(err, RateLimitError):
        return f"Winix is rate limiting requests for {name}, try again in a minute"
    if isinstance(err, UpstreamUnavailableError):
        return f"Winix didn't respond to the command for {name}, try again"
    return f"Winix rejected the command for {name}: {err}"
