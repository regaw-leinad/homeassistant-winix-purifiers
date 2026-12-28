"""The model catalog: when it is fetched, what it keeps, and what it answers."""

from __future__ import annotations

from typing import Any

from custom_components.winix_purifiers.api import WinixModel
from custom_components.winix_purifiers.catalog import MAX_AGE, ModelCatalog

C545 = WinixModel(model_id="C545", labels={"A04": "06:Sleep/01:Low/02:Mid/03:High/05:Turbo"})


class MemoryStore:
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data = data

    async def async_load(self) -> dict[str, Any] | None:
        return self.data

    async def async_save(self, data: dict[str, Any]) -> None:
        self.data = data


class Winix:
    def __init__(self, *models: WinixModel) -> None:
        self.models = list(models)
        self.calls = 0
        self.down = False

    async def fetch(self) -> list[WinixModel]:
        self.calls += 1
        if self.down:
            raise TimeoutError
        return self.models


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


async def started(store: MemoryStore, winix: Winix, clock: Clock) -> ModelCatalog:
    catalog = ModelCatalog(store, winix.fetch, clock)
    await catalog.load()
    await catalog.refresh_if_stale()
    return catalog


async def test_values_are_listed_lowest_first() -> None:
    catalog = await started(MemoryStore(), Winix(C545), Clock())

    assert catalog.values("C545", "A04") == ["01", "02", "03", "05", "06"]


async def test_a_model_or_attribute_winix_does_not_list_has_no_values() -> None:
    catalog = await started(MemoryStore(), Winix(C545), Clock())

    assert catalog.values("C545", "A08") is None
    assert catalog.values("T800", "A04") is None


async def test_a_restart_within_a_day_does_not_fetch_again() -> None:
    store, winix, clock = MemoryStore(), Winix(C545), Clock()
    await started(store, winix, clock)
    clock.now += MAX_AGE.total_seconds() - 1

    catalog = await started(store, winix, clock)

    assert winix.calls == 1
    assert catalog.values("C545", "A04") is not None


async def test_it_is_fetched_again_after_a_day() -> None:
    store, winix, clock = MemoryStore(), Winix(C545), Clock()
    catalog = await started(store, winix, clock)
    clock.now += MAX_AGE.total_seconds()

    await catalog.refresh_if_stale()

    assert winix.calls == 2


async def test_a_failed_fetch_keeps_what_was_saved() -> None:
    store, winix, clock = MemoryStore(), Winix(C545), Clock()
    catalog = await started(store, winix, clock)
    clock.now += MAX_AGE.total_seconds()
    winix.down = True

    await catalog.refresh_if_stale()

    assert catalog.values("C545", "A04") is not None


async def test_a_failed_first_fetch_leaves_it_empty_and_is_tried_again() -> None:
    store, winix, clock = MemoryStore(), Winix(C545), Clock()
    winix.down = True
    catalog = await started(store, winix, clock)
    assert catalog.values("C545", "A04") is None
    winix.down = False

    await catalog.refresh_if_stale()

    assert catalog.values("C545", "A04") is not None
