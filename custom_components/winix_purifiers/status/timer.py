"""A single pending call on Home Assistant's clock."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later


class Timer:
    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._cancel: CALLBACK_TYPE | None = None

    @property
    def pending(self) -> bool:
        return self._cancel is not None

    def start(self, seconds: float, action: Callable[[], None]) -> None:
        """Replaces whatever was pending."""
        self.cancel()

        @callback
        def fire(now: datetime) -> None:
            self._cancel = None
            action()

        self._cancel = async_call_later(self._hass, seconds, fire)

    def cancel(self) -> None:
        if not self._cancel:
            return
        self._cancel()
        self._cancel = None
