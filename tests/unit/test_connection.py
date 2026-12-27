"""The connection sensor, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.winix_purifiers.const import DOMAIN
from custom_components.winix_purifiers.status import LiveSettings

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_live import FakeLive
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account", "live")

DEVICE = "A1B2C3D4E5F6_livingroom"
UNIQUE_ID = "winix_purifiers_a1b2c3d4e5f6"


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Living Room", "A1B2C3D4E5F6")]


@pytest.fixture(autouse=True)
def device(fake_winix: FakeWinix) -> None:
    fake_winix.add_device(DEVICE, C545_ATTRIBUTES)


@pytest.fixture(autouse=True)
async def running(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    enable_custom_integrations: None,
    mock_account: Any,
    live: FakeLive,
    device: None,
) -> None:
    await setup_integration(hass, live_entry)


def connection(hass: HomeAssistant) -> str:
    return hass.states.get(entity_id(hass, "sensor", f"{UNIQUE_ID}_connection")).state


def fan(hass: HomeAssistant) -> str:
    return hass.states.get(entity_id(hass, "fan", UNIQUE_ID)).state


async def disconnect(hass: HomeAssistant, live: FakeLive, reason: str) -> None:
    live.presence(DEVICE, connected=False, reason=reason)
    await hass.async_block_till_done()


async def test_a_reachable_purifier_is_connected(hass: HomeAssistant) -> None:
    assert connection(hass) == "connected"


# What a C545 sent each time its Wi-Fi button was pressed.
async def test_a_purifier_that_closed_its_own_connection_had_its_wifi_turned_off(
    hass: HomeAssistant, live: FakeLive
) -> None:
    await disconnect(hass, live, "CLIENT_INITIATED_DISCONNECT")

    assert connection(hass) == "wifi_off"
    assert fan(hass) == STATE_UNAVAILABLE


@pytest.mark.parametrize("reason", ["MQTT_KEEP_ALIVE_TIMEOUT", "SERVER_INITIATED_DISCONNECT"])
async def test_any_other_disconnect_is_a_lost_connection(
    hass: HomeAssistant, live: FakeLive, reason: str
) -> None:
    await disconnect(hass, live, reason)

    assert connection(hass) == "lost"
    assert fan(hass) == STATE_UNAVAILABLE


async def test_it_is_connected_again_when_the_purifier_comes_back(
    hass: HomeAssistant, live: FakeLive
) -> None:
    await disconnect(hass, live, "CLIENT_INITIATED_DISCONNECT")

    live.presence(DEVICE, connected=True)
    await hass.async_block_till_done()

    assert connection(hass) == "connected"
    assert fan(hass) == STATE_ON


async def test_a_reading_that_lands_just_after_the_disconnect_does_not_bring_it_back(
    hass: HomeAssistant, live: FakeLive
) -> None:
    await disconnect(hass, live, "CLIENT_INITIATED_DISCONNECT")

    live.sensors(DEVICE, {"S07": "1.1", "S08": "108", "S14": "219"})
    await hass.async_block_till_done()

    assert connection(hass) == "wifi_off"
    assert fan(hass) == STATE_UNAVAILABLE


async def test_a_reading_well_after_the_disconnect_brings_it_back(
    hass: HomeAssistant, live: FakeLive, freezer: FrozenDateTimeFactory
) -> None:
    await disconnect(hass, live, "CLIENT_INITIATED_DISCONNECT")

    freezer.tick(timedelta(seconds=LiveSettings().late_report_window))
    async_fire_time_changed(hass)
    live.status(DEVICE, C545_ATTRIBUTES)
    await hass.async_block_till_done()

    assert connection(hass) == "connected"
    assert fan(hass) == STATE_ON


async def test_wifi_turned_off_is_kept_when_winix_refuses_the_next_check_in(
    hass: HomeAssistant, live: FakeLive, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    fake_winix.devices[DEVICE].connected = False
    await disconnect(hass, live, "CLIENT_INITIATED_DISCONNECT")

    freezer.tick(timedelta(seconds=LiveSettings().report_interval))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert connection(hass) == "wifi_off"


async def test_wifi_turned_off_is_kept_when_the_purifier_is_later_only_noticed_silent(
    hass: HomeAssistant, live: FakeLive, live_entry: MockConfigEntry
) -> None:
    await disconnect(hass, live, "CLIENT_INITIATED_DISCONNECT")

    for coordinator in hass.data[DOMAIN][live_entry.entry_id].values():
        coordinator.on_reachable(False)
    await hass.async_block_till_done()

    assert connection(hass) == "wifi_off"
