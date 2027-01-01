"""Status as purifiers push it over Winix's live connection."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any, Protocol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from ..api import WinixAttributesEvent, WinixEvent
from .live_device import LiveDevice, LiveSettings
from .source import AvailabilityCallback, WatchedDevice
from .timer import Timer

_LOGGER = logging.getLogger(__name__)


class EventStream(Protocol):
    def listen(
        self,
        on_event: Callable[[WinixEvent], None],
        on_close: Callable[[Exception | None], None],
    ) -> None: ...

    async def connect(self) -> None: ...

    async def close(self) -> None: ...


class PurifierSightings(Protocol):
    """Told what the connection shows about which purifiers are on the account."""

    def unknown(self, device_id: str) -> None:
        """A report came from a purifier that is not watched."""
        ...

    def unregistered(self, device_id: str) -> None:
        """Winix answered that a watched purifier is not registered."""
        ...


class LiveStatusSource:
    name = "live"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        stream: EventStream,
        settings: LiveSettings,
        sightings: PurifierSightings,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._stream = stream
        self._settings = settings
        self._sightings = sightings
        self._devices: dict[str, LiveDevice] = {}
        self._on_available: AvailabilityCallback = lambda available: None
        self._available: bool | None = None
        self._running = False
        self._connected = False
        # Connected, but no purifier answers. Only a message from one clears it.
        self._quiet = False
        self._reconnect_timer = Timer(hass)
        self._reconnect_delay = settings.reconnect_min
        stream.listen(self._on_event, self._on_close)

    async def start(self, on_available: AvailabilityCallback) -> None:
        self._on_available = on_available
        self._available = None
        self._running = True
        await self._connect()

    async def stop(self) -> None:
        self._running = False
        self._connected = False
        self._reconnect_timer.cancel()
        for device in self._devices.values():
            device.pause()
        self._devices.clear()
        await self._close_stream()

    async def watch(self, device: WatchedDevice) -> None:
        if previous := self._devices.get(device.device_id):
            previous.pause()

        live = LiveDevice(
            self._hass,
            self._entry,
            device,
            self._settings,
            self._on_missed_reply,
            lambda: self._sightings.unregistered(device.device_id),
        )
        self._devices[device.device_id] = live
        if not self._connected:
            return
        await live.resume()

    def refresh(self, device_id: str) -> None:
        if not self._connected:
            return
        if device := self._devices.get(device_id):
            device.refresh()

    async def _connect(self) -> None:
        try:
            await self._stream.connect()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Live updates: could not connect (%s: %s)", type(err).__name__, err)
            self._report_available()
            self._schedule_reconnect()
            return

        if not self._running:
            await self._close_stream()
            return

        _LOGGER.debug("Live updates: connected")
        self._connected = True
        self._report_available()
        await asyncio.gather(*(device.resume() for device in self._devices.values()))

    def _on_event(self, event: WinixEvent) -> None:
        if not self._running:
            return
        device = self._devices.get(event.device_id)
        if not device:
            # A purifier paired or shared since the list was read reports like any other.
            if isinstance(event, WinixAttributesEvent):
                self._sightings.unknown(event.device_id)
            return

        if isinstance(event, WinixAttributesEvent):
            self._reconnect_delay = self._settings.reconnect_min
            self._quiet = False
            self._report_available()
        device.handle(event)

    def _on_close(self, error: Exception | None) -> None:
        if not self._running:
            return
        _LOGGER.debug("Live updates: connection closed (%s)", error or "no error")
        self._disconnected()

    def _on_missed_reply(self) -> None:
        if not self._connected or not self._none_answering():
            return
        _LOGGER.debug("Live updates: no purifier is answering, reconnecting")
        self._quiet = True
        self._in_background(self._close_stream(), "close")
        self._disconnected()

    def _none_answering(self) -> bool:
        devices = self._devices.values()
        return any(d.silent for d in devices) and not any(d.healthy for d in devices)

    def _disconnected(self) -> None:
        self._connected = False
        for device in self._devices.values():
            device.pause()
        self._report_available()
        self._schedule_reconnect()

    def _report_available(self) -> None:
        available = self._connected and not self._quiet
        if available == self._available:
            return
        self._available = available
        self._on_available(available)

    def _schedule_reconnect(self) -> None:
        delay = self._reconnect_delay
        self._reconnect_delay = min(delay * 2, self._settings.reconnect_max)
        self._reconnect_timer.start(delay, lambda: self._in_background(self._connect(), "connect"))

    async def _close_stream(self) -> None:
        try:
            await self._stream.close()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Live updates: close failed (%s: %s)", type(err).__name__, err)

    def _in_background(self, work: Coroutine[Any, Any, None], what: str) -> None:
        self._entry.async_create_background_task(self._hass, work, f"winix live {what}")
