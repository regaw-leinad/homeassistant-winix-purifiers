"""One purifier on the live connection."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from ..api import (
    DeviceNotConnectedError,
    DeviceNotRegisteredError,
    RateLimitError,
    WinixApiError,
    WinixEvent,
    WinixEventApi,
    WinixPresenceEvent,
)
from .source import StatusReport, WatchedDevice
from .timer import Timer

_LOGGER = logging.getLogger(__name__)

_REPORTS = (WinixEventApi.STATUS, WinixEventApi.SENSORS)


@dataclass(frozen=True)
class LiveSettings:
    # Winix pushes changes; this check-in catches the small sensor drifts it doesn't push.
    report_interval: float = 300
    refresh_delay: float = 3
    reply_timeout: float = 10
    unreachable_after_missed_replies: int = 2
    reconnect_min: float = 5
    reconnect_max: float = 300
    # Used when Winix sends no Retry-After.
    rate_limit_pause: float = 600
    # A reading sent just before a purifier drops off can arrive after Winix says it left.
    late_report_window: float = 10


class LiveDevice:
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: WatchedDevice,
        settings: LiveSettings,
        on_missed_reply: Callable[[], None],
        on_unregistered: Callable[[], None],
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._device = device
        self._settings = settings
        self._on_missed_reply = on_missed_reply
        self._on_unregistered = on_unregistered
        self._report_timer = Timer(hass)
        self._refresh_timer = Timer(hass)
        self._reply_timer = Timer(hass)
        self._late_report_timer = Timer(hass)
        self._reply: asyncio.Future[None] | None = None
        self._missed_replies = 0
        self._offline = False
        self._rate_limited_until = 0.0

    @property
    def silent(self) -> bool:
        """Not answering, with no word from Winix that it went offline."""
        return (
            not self._offline
            and self._missed_replies >= self._settings.unreachable_after_missed_replies
        )

    @property
    def healthy(self) -> bool:
        return not self._offline and not self.silent

    async def resume(self) -> None:
        """Resolves once the purifier has reported or the wait for it ran out."""
        self._schedule_report()
        await self._ask()

    def pause(self) -> None:
        self._report_timer.cancel()
        self._refresh_timer.cancel()
        self._late_report_timer.cancel()
        self._settle_reply()

    def refresh(self) -> None:
        self._refresh_timer.start(self._settings.refresh_delay, self._ask_in_background)

    def handle(self, event: WinixEvent) -> None:
        name = self._device.name
        if isinstance(event, WinixPresenceEvent):
            self._handle_presence(event)
            return
        if event.api_no not in _REPORTS or self._late_report_timer.pending:
            return

        _LOGGER.debug("%s live %s: %s", name, event.api_no, event.attributes)
        self._offline = False
        self._missed_replies = 0
        complete = event.api_no == WinixEventApi.STATUS
        self._device.listener.on_status(StatusReport(event.attributes, complete=complete))
        if complete:
            self._settle_reply()

    def _handle_presence(self, event: WinixPresenceEvent) -> None:
        name = self._device.name
        if event.connected and self._offline:
            _LOGGER.info("%s reconnected to Winix", name)
        if not event.connected and not self._offline:
            _LOGGER.warning(
                "%s is not connected to Winix (%s)", name, event.disconnect_reason or "offline"
            )
        self._offline = not event.connected
        self._late_report_timer.cancel()
        if not event.connected:
            self._late_report_timer.start(self._settings.late_report_window, lambda: None)
        self._device.listener.on_reachable(event.connected, event.disconnect_reason)

    def _schedule_report(self) -> None:
        self._report_timer.start(self._settings.report_interval, self._report)

    def _report(self) -> None:
        self._schedule_report()
        self._ask_in_background()

    def _ask_in_background(self) -> None:
        self._entry.async_create_background_task(
            self._hass, self._ask(), f"winix live ask {self._device.name}"
        )

    async def _ask(self) -> None:
        if time.monotonic() < self._rate_limited_until:
            return

        reply = self._wait_for_reply()
        try:
            await self._device.client.request_status()
        except WinixApiError as err:
            self._settle_reply()
            self._on_request_error(err)
        await reply

    def _on_request_error(self, err: WinixApiError) -> None:
        name = self._device.name
        if isinstance(err, DeviceNotConnectedError):
            self._went_offline()
            return
        if isinstance(err, DeviceNotRegisteredError):
            self._went_offline()
            self._on_unregistered()
            return
        if not isinstance(err, RateLimitError):
            _LOGGER.debug("%s live status request failed: %s: %s", name, type(err).__name__, err)
            return

        pause = err.retry_after or self._settings.rate_limit_pause
        self._rate_limited_until = time.monotonic() + pause
        _LOGGER.warning(
            "%s live status request was rate limited by Winix, not asking again for %.0fs",
            name,
            pause,
        )

    def _went_offline(self) -> None:
        if not self._offline:
            _LOGGER.warning("%s is not connected to Winix (offline)", self._device.name)
        self._offline = True
        self._device.listener.on_reachable(False)

    def _wait_for_reply(self) -> asyncio.Future[None]:
        self._settle_reply()
        reply: asyncio.Future[None] = self._hass.loop.create_future()
        self._reply = reply
        self._reply_timer.start(self._settings.reply_timeout, self._on_no_reply)
        return reply

    def _on_no_reply(self) -> None:
        self._settle_reply()
        self._missed_replies += 1
        limit = self._settings.unreachable_after_missed_replies
        _LOGGER.debug(
            "%s gave no live reply (%d in a row)", self._device.name, self._missed_replies
        )
        if self._missed_replies == limit and not self._offline:
            _LOGGER.warning(
                "%s is not answering live update requests. If it stays unresponsive while the "
                "Winix app can reach it, turn off live updates in the integration's options",
                self._device.name,
            )
        if self._missed_replies >= limit:
            self._device.listener.on_reachable(False)
        self._on_missed_reply()

    def _settle_reply(self) -> None:
        self._reply_timer.cancel()
        reply, self._reply = self._reply, None
        if reply and not reply.done():
            reply.set_result(None)
