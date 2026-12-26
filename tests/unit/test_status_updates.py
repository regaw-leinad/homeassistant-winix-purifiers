"""Telling live updates from polling, in the sensor, the log and diagnostics."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.winix_purifiers.const import DEFAULT_SCAN_INTERVAL
from custom_components.winix_purifiers.diagnostics import async_get_config_entry_diagnostics
from custom_components.winix_purifiers.status import FailoverSettings, LiveSettings

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_live import FakeLive
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account", "live")

DEVICE = "A1B2C3D4E5F6_livingroom"
LIVE = LiveSettings()
GRACE = FailoverSettings().grace
POLLING_TOOK_OVER = f"checked every {DEFAULT_SCAN_INTERVAL} seconds"
LIVE_IS_BACK = "Live updates from Winix are back"


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Living Room", "A1B2C3D4E5F6")]


@pytest.fixture(autouse=True)
def device(fake_winix: FakeWinix) -> None:
    fake_winix.add_device(DEVICE, C545_ATTRIBUTES)


@pytest.fixture(autouse=True)
def log(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.INFO, logger="custom_components.winix_purifiers")
    return caplog


def status_updates(hass: HomeAssistant) -> str:
    sensor = entity_id(hass, "sensor", "winix_purifiers_a1b2c3d4e5f6_status_updates")
    return hass.states.get(sensor).state


def logged(log: pytest.LogCaptureFixture, text: str) -> int:
    return sum(1 for record in log.records if text in record.getMessage())


async def advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    for _ in range(50):
        await asyncio.sleep(0)


async def test_it_is_live_when_the_live_connection_works(
    hass: HomeAssistant, live_entry: MockConfigEntry, log: pytest.LogCaptureFixture
) -> None:
    await setup_integration(hass, live_entry)

    assert status_updates(hass) == "live"
    assert logged(log, POLLING_TOOK_OVER) == 0
    assert logged(log, LIVE_IS_BACK) == 0


async def test_it_is_polling_without_a_warning_when_live_updates_are_turned_off(
    hass: HomeAssistant, config_entry: MockConfigEntry, log: pytest.LogCaptureFixture
) -> None:
    await setup_integration(hass, config_entry)

    assert status_updates(hass) == "polling"
    assert logged(log, POLLING_TOOK_OVER) == 0


async def test_it_is_polling_from_the_start_when_the_live_connection_fails(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    live: FakeLive,
    log: pytest.LogCaptureFixture,
) -> None:
    live.connect_failures = [ConnectionError("refused")] * 2

    await setup_integration(hass, live_entry)

    assert status_updates(hass) == "polling"
    assert logged(log, POLLING_TOOK_OVER) == 1


async def test_a_short_drop_stays_live(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
    log: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)

    live.drop()
    await advance(hass, freezer, 0)
    assert status_updates(hass) == "live"

    await advance(hass, freezer, LIVE.reconnect_min)
    assert status_updates(hass) == "live"
    assert logged(log, POLLING_TOOK_OVER) == 0
    assert logged(log, LIVE_IS_BACK) == 0


async def test_it_turns_to_polling_when_the_connection_stays_down_and_back_when_it_returns(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
    log: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)
    live.connect_failures = [ConnectionError("refused")] * 100

    live.drop()
    await advance(hass, freezer, GRACE - 1)
    assert status_updates(hass) == "live"

    await advance(hass, freezer, 1)
    assert status_updates(hass) == "polling"
    assert logged(log, POLLING_TOOK_OVER) == 1

    live.connect_failures = []
    await advance(hass, freezer, LIVE.reconnect_max)
    assert status_updates(hass) == "live"
    assert logged(log, LIVE_IS_BACK) == 1
    assert logged(log, POLLING_TOOK_OVER) == 1


async def test_diagnostics_say_which_one_is_in_use(
    hass: HomeAssistant, live_entry: MockConfigEntry
) -> None:
    await setup_integration(hass, live_entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, live_entry)

    assert diagnostics["status_updates"] == "live"
