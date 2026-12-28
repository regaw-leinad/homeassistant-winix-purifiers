"""What real C545 purifiers sent, replayed into a real Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.winix_purifiers.status import LiveSettings

from .conftest import C545_ATTRIBUTES, advance, entity_id, setup_integration, winix_device
from .fake_live import FakeLive
from .fake_winix import FakeWinix
from .recordings import recording, replay, through_disconnect

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account", "live")

DEVICE = "A1B2C3D4E5F6_livingroom"
UNIQUE_ID = "winix_purifiers_a1b2c3d4e5f6"
NOT_REGISTERED = {
    "statusCode": 200,
    "headers": {"resultCode": "F100", "resultMessage": "device not registered"},
}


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


def fan(hass: HomeAssistant) -> Any:
    return hass.states.get(entity_id(hass, "fan", UNIQUE_ID))


# Buttons pressed for a few seconds, then a short press of the Wi-Fi button and one more to
# turn it back on. Readings and timing are from the debug log, not a raw capture.
async def test_buttons_then_a_short_wifi_button_press(
    hass: HomeAssistant, live: FakeLive, freezer: FrozenDateTimeFactory
) -> None:
    pressed, back_on = through_disconnect(recording("c545-buttons-then-wifi-button"))

    at = await replay(hass, freezer, live, pressed)
    assert connection(hass) == "wifi_off"
    assert fan(hass).state == STATE_UNAVAILABLE

    await advance(hass, freezer, 1)
    live.sensors(DEVICE, {"S07": "1.0", "S08": "100", "S14": "219"})
    await hass.async_block_till_done()
    assert connection(hass) == "wifi_off"

    await replay(hass, freezer, live, back_on, after=at + 1000)
    assert connection(hass) == "connected"
    assert fan(hass).state == STATE_ON
    assert fan(hass).attributes["preset_mode"] == "Auto"


async def test_the_wifi_button_pressed_back_on_within_seconds_shows_connected_at_once(
    hass: HomeAssistant, live: FakeLive, freezer: FrozenDateTimeFactory
) -> None:
    pressed, back_on = through_disconnect(recording("c545-buttons-then-wifi-button"))
    await replay(hass, freezer, live, pressed)

    await advance(hass, freezer, LiveSettings().late_report_window / 2)
    for message in back_on:
        live.publish(message["topic"], message["payload"])
    await hass.async_block_till_done()

    assert connection(hass) == "connected"
    assert fan(hass).state == STATE_ON


# A 3 second hold starts pairing mode. The purifier says nothing, and Winix notices later.
async def test_the_wifi_button_held_reads_as_a_lost_connection(
    hass: HomeAssistant, live: FakeLive, freezer: FrozenDateTimeFactory
) -> None:
    await replay(hass, freezer, live, recording("c545-wifi-button-held"))

    assert connection(hass) == "lost"
    assert fan(hass).state == STATE_UNAVAILABLE


# Paired again, a purifier reports under a new device ID and Winix forgets the old one.
async def test_a_purifier_paired_again_stays_unavailable_under_its_old_id(
    hass: HomeAssistant,
    live: FakeLive,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_winix.fail_until_healed(DEVICE, "request", NOT_REGISTERED)
    await advance(hass, freezer, LiveSettings().report_interval)
    assert fan(hass).state == STATE_UNAVAILABLE

    await replay(hass, freezer, live, recording("c545-re-paired"))

    assert fan(hass).state == STATE_UNAVAILABLE
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def sensor(hass: HomeAssistant, key: str) -> str:
    return hass.states.get(entity_id(hass, "sensor", f"{UNIQUE_ID}_{key}")).state


# Bad air held by the sensor, then left to clear. The light went blue, yellow, red, yellow, blue.
async def test_air_quality_follows_the_purifiers_light(
    hass: HomeAssistant, live: FakeLive, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    levels, gas_readings, speeds = [], [], []
    at = 0

    for message in recording("c545-air-quality-cycle"):
        fake_winix.devices[DEVICE].attributes.update(message["payload"]["values"]["attributes"])
        at = await replay(hass, freezer, live, [message], at)
        levels.append(sensor(hass, "air_quality_level"))
        gas_readings.append(sensor(hass, "gas_sensor"))
        speeds.append(fan(hass).attributes["percentage"])

    assert levels == ["good", "fair", "poor", "poor", "fair", "fair", "fair", "good"]
    assert gas_readings == ["101", "109", "116", "103", "103", "103", "102", "102"]
    assert speeds == [25, 50, 75, 75, 75, 50, 50, 25]
