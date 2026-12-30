"""Where each purifier's virtual or persistent child lock is remembered across restarts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .settings_hold import HoldStore

_VERSION = 1
_SAVE_DELAY_SECONDS = 1


class HoldStorage:
    """One file per config entry, keyed by purifier."""

    def __init__(self, hass: HomeAssistant, entry_id: str, name: str = "holds") -> None:
        self._store: Store[dict[str, dict[str, Any]]] = Store(
            hass, _VERSION, f"{DOMAIN}.{entry_id}.{name}"
        )
        self._holds: dict[str, dict[str, Any]] = {}

    async def async_load(self) -> None:
        self._holds.update(await self._store.async_load() or {})

    async def async_save(self) -> None:
        """Writes now what was waiting to be written."""
        await self._store.async_save(self._holds)

    async def async_remove(self) -> None:
        await self._store.async_remove()

    def for_purifier(self, key: str) -> HoldStore:
        return _PurifierHoldStore(self._holds, key, self._save_soon)

    def _save_soon(self) -> None:
        self._store.async_delay_save(lambda: self._holds, _SAVE_DELAY_SECONDS)


class _PurifierHoldStore:
    def __init__(
        self, holds: dict[str, dict[str, Any]], key: str, changed: Callable[[], None]
    ) -> None:
        self._holds = holds
        self._key = key
        self._changed = changed

    def load(self) -> dict[str, Any] | None:
        return self._holds.get(self._key)

    def save(self, state: dict[str, Any] | None) -> None:
        if state is None:
            self._holds.pop(self._key, None)
        else:
            self._holds[self._key] = state
        self._changed()
