"""Per-device data coordinator for Winix Purifiers."""

from __future__ import annotations

import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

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
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN, RATE_LIMIT_RETRY_SECONDS, UNREACHABLE_THRESHOLD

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
        # Set before the first poll so entities can be built even if that poll fails.
        self.data = device_data

    @property
    def device_id(self) -> str:
        return self._device_data.info.device_id

    async def _async_update_data(self) -> WinixDeviceData:
        """Poll this device for current status."""
        data = self._device_data

        try:
            connected = await data.client.is_connected()
            if connected:
                data.status = await data.client.get_status()
        except RateLimitError as err:
            raise UpdateFailed(
                f"rate limited by Winix: {err}", retry_after=RATE_LIMIT_RETRY_SECONDS
            ) from err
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

    async def async_send_command(
        self,
        command: Callable[[], Coroutine[Any, Any, None]],
        optimistic_update: Callable[[DeviceStatus], None] | None = None,
    ) -> None:
        """Send a command to this device with optimistic state update."""
        if optimistic_update:
            optimistic_update(self._device_data.status)
            self.async_set_updated_data(self._device_data)

        await command()
