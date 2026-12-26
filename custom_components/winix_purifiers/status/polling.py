"""Status by asking Winix on a timer."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from ..api import NoDataError, RateLimitError, UpstreamUnavailableError, WinixApiError
from ..const import (
    DOMAIN,
    RATE_LIMIT_MARGIN_SECONDS,
    RATE_LIMIT_PAUSE_SECONDS,
    UNREACHABLE_THRESHOLD,
)
from .request_window import RequestWindow
from .source import AvailabilityCallback, StatusReport, WatchedDevice
from .timer import Timer

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class PollingSettings:
    interval: timedelta
    # How long after a command to read a purifier ahead of its next poll.
    refresh_delay: float = 3
    # Winix blocks a purifier that is read too often. Early reads count toward this too.
    requests_per_window: int = 8
    window: float = 600

    @property
    def early_reads_per_window(self) -> int:
        """What the limit leaves over once the regular polls are counted."""
        regular = math.ceil(self.window / self.interval.total_seconds())
        return max(0, self.requests_per_window - regular)


class PollingStatusSource:
    name = "polling"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, settings: PollingSettings) -> None:
        self._hass = hass
        self._entry = entry
        self._settings = settings
        self._pollers: dict[str, DevicePoller] = {}

    async def start(self, on_available: AvailabilityCallback) -> None:
        on_available(True)

    async def stop(self) -> None:
        pollers = list(self._pollers.values())
        self._pollers.clear()
        for poller in pollers:
            await poller.async_shutdown()

    async def watch(self, device: WatchedDevice) -> None:
        if previous := self._pollers.pop(device.device_id, None):
            await previous.async_shutdown()

        poller = DevicePoller(self._hass, self._entry, device, self._settings)
        self._pollers[device.device_id] = poller
        # Not first_refresh: one device's Winix hiccup shouldn't hold back the others.
        await poller.async_refresh()

    def refresh(self, device_id: str) -> None:
        if poller := self._pollers.get(device_id):
            poller.read_early()


class DevicePoller(DataUpdateCoordinator[None]):
    """Polls one purifier, using the coordinator for its timer, backoff and logging."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: WatchedDevice,
        settings: PollingSettings,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{device.name}",
            update_interval=settings.interval,
        )
        self._device = device
        self._settings = settings
        self._failures = 0
        self._connected: bool | None = None
        self._paused_until: datetime | None = None
        self._early_reads = RequestWindow(
            settings.early_reads_per_window, settings.window, lambda: dt_util.utcnow().timestamp()
        )
        self._early_timer = Timer(hass)
        # The coordinator only keeps its timer running while something listens.
        self.async_add_listener(lambda: None)

    def read_early(self) -> None:
        """Without room for an early read, the next regular poll stands."""
        if self._early_timer.pending or self._pause_remaining() or self._early_reads.wait():
            return
        self._early_reads.record()
        self._early_timer.start(self._settings.refresh_delay, self._read_now)

    async def async_shutdown(self) -> None:
        self._early_timer.cancel()
        await super().async_shutdown()

    def _read_now(self) -> None:
        self.config_entry.async_create_background_task(
            self.hass, self.async_refresh(), "winix early read"
        )

    async def _async_update_data(self) -> None:
        if remaining := self._pause_remaining():
            raise UpdateFailed(
                f"rate limited by Winix, retrying in {remaining:.0f}s", retry_after=remaining
            )

        client = self._device.client
        try:
            connected = await client.is_connected()
            attributes = await client.get_raw_attributes() if connected else None
        except RateLimitError as err:
            pause = (err.retry_after or RATE_LIMIT_PAUSE_SECONDS) + RATE_LIMIT_MARGIN_SECONDS
            self._paused_until = dt_util.utcnow() + timedelta(seconds=pause)
            raise UpdateFailed(f"rate limited by Winix: {err}", retry_after=pause) from err
        except (UpstreamUnavailableError, NoDataError) as err:
            # Winix-side hiccup: keep last-known state and stay available.
            raise UpdateFailed(f"Winix unavailable: {type(err).__name__}: {err}") from err
        except WinixApiError as err:
            self._failed()
            raise UpdateFailed(str(err)) from err
        except Exception:
            self._failed()
            raise

        self._failures = 0
        self._log_connection(connected)
        if attributes is None:
            self._device.listener.on_reachable(False)
            return
        self._device.listener.on_status(StatusReport(attributes, complete=True))

    def _failed(self) -> None:
        self._failures += 1
        if self._failures == UNREACHABLE_THRESHOLD:
            self._device.listener.on_reachable(False)

    def _pause_remaining(self) -> float:
        if self._paused_until is None:
            return 0
        return max(0, (self._paused_until - dt_util.utcnow()).total_seconds())

    def _log_connection(self, connected: bool) -> None:
        if connected == self._connected:
            return
        if not connected:
            _LOGGER.warning(
                "%s is not connected to Winix (unplugged or offline)", self._device.name
            )
        elif self._connected is False:
            _LOGGER.info("%s reconnected to Winix", self._device.name)
        self._connected = connected
