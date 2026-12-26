"""Runs the first status source that works and falls back down the list."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .source import AvailabilityCallback, StatusListener, StatusReport, StatusSource, WatchedDevice
from .timer import Timer

_LOGGER = logging.getLogger(__name__)

# Given the name of the source now in use, or None while none is.
ActiveCallback = Callable[[str | None], None]


@dataclass(frozen=True)
class FailoverSettings:
    # How long a source that was working may stay down before the next one takes over.
    grace: float = 120


@dataclass
class _Entry:
    source: StatusSource
    grace_timer: Timer
    started: bool = False
    available: bool = False


@dataclass(frozen=True)
class _OnlyWhenActive:
    """Passes a source's readings on only while that source is the one in use."""

    failover: FailoverStatusSource
    index: int
    listener: StatusListener

    def on_status(self, report: StatusReport) -> None:
        if self.failover.active_index == self.index:
            self.listener.on_status(report)

    def on_reachable(self, reachable: bool, reason: str | None = None) -> None:
        if self.failover.active_index == self.index:
            self.listener.on_reachable(reachable, reason)


class FailoverStatusSource:
    """Sources are tried in the order given."""

    name = "failover"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        sources: list[StatusSource],
        settings: FailoverSettings,
        on_active: ActiveCallback,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._settings = settings
        self._on_active = on_active
        self._active_name: str | None = None
        self._entries = [_Entry(source, Timer(hass)) for source in sources]
        self._watched: dict[str, WatchedDevice] = {}
        self._on_available: AvailabilityCallback = lambda available: None
        self._available: bool | None = None

    @property
    def active_index(self) -> int | None:
        return next((i for i, entry in enumerate(self._entries) if entry.available), None)

    @property
    def active_name(self) -> str | None:
        index = self.active_index
        return None if index is None else self._entries[index].source.name

    async def start(self, on_available: AvailabilityCallback) -> None:
        self._on_available = on_available
        self._available = None
        await self._start_from(0)
        self._settle()

    async def stop(self) -> None:
        await asyncio.gather(*(self._stop_entry(entry) for entry in self._entries))
        self._watched.clear()

    async def watch(self, device: WatchedDevice) -> None:
        self._watched[device.device_id] = device
        await asyncio.gather(
            *(self._watch_on(index, device) for index in range(len(self._entries)))
        )

    def refresh(self, device_id: str) -> None:
        index = self.active_index
        if index is None:
            return
        self._entries[index].source.refresh(device_id)

    async def _start_from(self, index: int) -> None:
        if index >= len(self._entries):
            return
        entry = self._entries[index]
        if entry.started or any(earlier.available for earlier in self._entries[:index]):
            return

        _LOGGER.debug("Status source %s: starting", entry.source.name)
        entry.started = True
        await entry.source.start(lambda available: self._on_source_available(index, available))
        await asyncio.gather(*(self._watch_on(index, device) for device in self._watched.values()))

        if not entry.available:
            await self._start_from(index + 1)

    async def _watch_on(self, index: int, device: WatchedDevice) -> None:
        entry = self._entries[index]
        if not entry.started:
            return
        listener = _OnlyWhenActive(self, index, device.listener)
        await entry.source.watch(WatchedDevice(device.name, device.client, listener))

    def _on_source_available(self, index: int, available: bool) -> None:
        entry = self._entries[index]
        if not entry.started:
            return

        was_available = entry.available
        entry.available = available
        entry.grace_timer.cancel()
        if was_available == available:
            return

        _LOGGER.debug(
            "Status source %s: %s", entry.source.name, "available" if available else "unavailable"
        )
        if not available:
            entry.grace_timer.start(
                self._settings.grace, lambda: self._in_background(self._start_from(index + 1))
            )
        self._settle()

    def _settle(self) -> None:
        active = self.active_index
        if active is not None:
            for entry in self._entries[active + 1 :]:
                if entry.started:
                    self._in_background(self._stop_entry(entry))

        name = self.active_name
        if name != self._active_name:
            self._active_name = name
            self._on_active(name)

        available = active is not None
        if available == self._available:
            return
        self._available = available
        self._on_available(available)

    async def _stop_entry(self, entry: _Entry) -> None:
        if not entry.started:
            return
        _LOGGER.debug("Status source %s: stopping", entry.source.name)
        entry.started = False
        entry.available = False
        entry.grace_timer.cancel()
        try:
            await entry.source.stop()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Status source %s: stop failed (%s)", entry.source.name, err)

    def _in_background(self, work: Coroutine[Any, Any, None]) -> None:
        self._entry.async_create_background_task(self._hass, work, "winix status failover")
