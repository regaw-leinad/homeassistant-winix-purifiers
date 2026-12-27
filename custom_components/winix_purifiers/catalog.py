"""Winix's value labels per model, kept on disk. Live status decides what a purifier supports."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any, Protocol

from .api import WinixModel
from .const import LOGGER

MAX_AGE = timedelta(days=1)
CHECK_INTERVAL = timedelta(hours=1)


class CatalogStore(Protocol):
    async def async_load(self) -> dict[str, Any] | None: ...

    async def async_save(self, data: dict[str, Any]) -> None: ...


class ModelCatalog:
    def __init__(
        self,
        store: CatalogStore,
        fetch: Callable[[], Awaitable[list[WinixModel]]],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._fetch = fetch
        self._clock = clock
        self._fetched_at = 0.0
        self._models: dict[str, dict[str, str]] = {}

    async def load(self) -> None:
        cache = await self._store.async_load()
        if cache:
            self._fetched_at = cache["fetched_at"]
            self._models = cache["models"]

    def values(self, model_id: str, attribute: str) -> list[str] | None:
        """The values a model lists for an attribute, lowest first. None when it lists none."""
        labels = self._models.get(model_id, {}).get(attribute)
        if not labels:
            return None
        return sorted((label.split(":")[0] for label in labels.split("/")), key=_as_number)

    async def refresh_if_stale(self, _now: datetime | None = None) -> None:
        if self._models and self._clock() - self._fetched_at < MAX_AGE.total_seconds():
            return

        try:
            models = await self._fetch()
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Could not refresh the Winix model catalog (%s)", err)
            return

        self._fetched_at = self._clock()
        self._models = {}
        for model in models:
            self._models.setdefault(model.model_id, model.labels)
        await self._store.async_save({"fetched_at": self._fetched_at, "models": self._models})


def _as_number(value: str) -> float:
    try:
        return float(value)
    except ValueError:
        return float("inf")
