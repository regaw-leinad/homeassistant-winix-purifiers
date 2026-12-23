"""Switches and selects, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

import pytest
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant.common import MockConfigEntry

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account")

DEVICE = "A1B2C3D4E5F6_livingroom"
UNIQUE_ID = "winix_purifiers_a1b2c3d4e5f6"
# A purifier with every setting: child lock, pollution lamp, UV, timer and display brightness.
ATTRIBUTES = {**C545_ATTRIBUTES, "A08": "0", "A09": "1", "A10": "0", "A15": "0", "A16": "70"}
OFF = {**ATTRIBUTES, "A02": "0", "A07": "0"}


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Living Room", "A1B2C3D4E5F6")]


def switch(hass: HomeAssistant, key: str) -> str:
    return entity_id(hass, "switch", f"{UNIQUE_ID}_{key}")


def select(hass: HomeAssistant, key: str) -> str:
    return entity_id(hass, "select", f"{UNIQUE_ID}_{key}")


async def turn(hass: HomeAssistant, entity: str, on: bool) -> None:
    await hass.services.async_call(
        "switch", "turn_on" if on else "turn_off", {ATTR_ENTITY_ID: entity}, blocking=True
    )


async def choose(hass: HomeAssistant, entity: str, option: str) -> None:
    await hass.services.async_call(
        "select", "select_option", {ATTR_ENTITY_ID: entity, "option": option}, blocking=True
    )


@pytest.mark.parametrize(
    ("key", "attribute", "starts_on"),
    [
        pytest.param("plasmawave", "A07", True, id="plasmawave"),
        pytest.param("child_lock", "A08", False, id="child lock"),
        pytest.param("pollution_lamp", "A09", True, id="pollution lamp"),
        pytest.param("uv", "A10", False, id="uv"),
    ],
)
async def test_switch_shows_and_sets_its_setting(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    key: str,
    attribute: str,
    starts_on: bool,
) -> None:
    fake_winix.add_device(DEVICE, ATTRIBUTES)
    await setup_integration(hass, config_entry)
    entity = switch(hass, key)
    assert hass.states.get(entity).state == (STATE_ON if starts_on else STATE_OFF)

    await turn(hass, entity, not starts_on)

    assert fake_winix.writes == [(DEVICE, attribute, "0" if starts_on else "1")]
    assert hass.states.get(entity).state == (STATE_OFF if starts_on else STATE_ON)


@pytest.mark.parametrize(
    ("option", "value"), [("Off", "0"), ("Low", "30"), ("Medium", "70"), ("High", "100")]
)
async def test_display_brightness_shows_and_sets_each_level(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    option: str,
    value: str,
) -> None:
    fake_winix.add_device(DEVICE, ATTRIBUTES)
    await setup_integration(hass, config_entry)
    entity = select(hass, "brightness")
    assert hass.states.get(entity).state == "Medium"

    await choose(hass, entity, option)

    assert fake_winix.writes == ([] if option == "Medium" else [(DEVICE, "A16", value)])
    assert hass.states.get(entity).state == option


@pytest.mark.parametrize(
    ("option", "value"),
    [("1 hour", "1"), ("2 hours", "2"), ("4 hours", "4"), ("8 hours", "8"), ("12 hours", "12")],
)
async def test_timer_shows_and_sets_each_length(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    option: str,
    value: str,
) -> None:
    fake_winix.add_device(DEVICE, ATTRIBUTES)
    await setup_integration(hass, config_entry)
    entity = select(hass, "timer")
    assert hass.states.get(entity).state == "Off"

    await choose(hass, entity, option)

    assert fake_winix.writes == [(DEVICE, "A15", value)]
    assert hass.states.get(entity).state == option


async def test_plasmawave_turned_on_while_off_turns_the_purifier_on_first(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, OFF)
    await setup_integration(hass, config_entry)

    await turn(hass, switch(hass, "plasmawave"), on=True)

    assert fake_winix.writes == [(DEVICE, "A02", "1"), (DEVICE, "A07", "1")]
    assert hass.states.get(entity_id(hass, "fan", UNIQUE_ID)).state == STATE_ON
    assert hass.states.get(switch(hass, "plasmawave")).state == STATE_ON


async def test_plasmawave_turned_off_while_off_leaves_the_purifier_off(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, {**OFF, "A07": "1"})
    await setup_integration(hass, config_entry)

    await turn(hass, switch(hass, "plasmawave"), on=False)

    assert fake_winix.writes == [(DEVICE, "A07", "0")]
    assert hass.states.get(entity_id(hass, "fan", UNIQUE_ID)).state == STATE_OFF


async def test_child_lock_cannot_be_changed_while_off(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, OFF)
    await setup_integration(hass, config_entry)

    with pytest.raises(ServiceValidationError, match="Turn on Living Room"):
        await turn(hass, switch(hass, "child_lock"), on=True)

    assert fake_winix.writes == []
    assert hass.states.get(switch(hass, "child_lock")).state == STATE_OFF


async def test_display_brightness_cannot_be_changed_while_off(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, OFF)
    await setup_integration(hass, config_entry)

    with pytest.raises(ServiceValidationError, match="Turn on Living Room"):
        await choose(hass, select(hass, "brightness"), "Off")

    assert fake_winix.writes == []
    assert hass.states.get(select(hass, "brightness")).state == "Medium"


@pytest.mark.parametrize(("key", "attribute"), [("pollution_lamp", "A09"), ("uv", "A10")])
async def test_lamp_and_uv_are_sent_while_off_without_turning_the_purifier_on(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    key: str,
    attribute: str,
) -> None:
    fake_winix.add_device(DEVICE, {**OFF, "A09": "0", "A10": "0"})
    await setup_integration(hass, config_entry)

    await turn(hass, switch(hass, key), on=True)

    assert fake_winix.writes == [(DEVICE, attribute, "1")]
