"""Commands, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.winix_purifiers.const import DEFAULT_SCAN_INTERVAL
from custom_components.winix_purifiers.control_loop import ControlSettings

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account")

DEVICE = "A1B2C3D4E5F6_livingroom"
PERCENT_BY_AIRFLOW = {"01": 25, "02": 50, "03": 75, "05": 100}


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Living Room", "A1B2C3D4E5F6")]


@pytest.fixture(autouse=True)
def device(fake_winix: FakeWinix) -> None:
    fake_winix.add_device(DEVICE, C545_ATTRIBUTES)


def fan(hass: HomeAssistant) -> str:
    return entity_id(hass, "fan", "winix_purifiers_a1b2c3d4e5f6")


def assert_shows_device(hass: HomeAssistant, fake_winix: FakeWinix) -> None:
    """The fan entity reflects what the device actually has."""
    attrs = fake_winix.devices[DEVICE].attributes
    state = hass.states.get(fan(hass))
    assert state.state == (STATE_ON if attrs["A02"] == "1" else STATE_OFF)
    assert state.attributes["preset_mode"] == ("Auto" if attrs["A03"] == "01" else None)
    if attrs["A02"] == "1":
        assert state.attributes["percentage"] == PERCENT_BY_AIRFLOW[attrs["A04"]]


async def tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    """Advance time without waiting on tasks, since the command under test is still running."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    for _ in range(20):
        await asyncio.sleep(0)


async def set_percentage(hass: HomeAssistant, percentage: int) -> None:
    await hass.services.async_call(
        "fan",
        "set_percentage",
        {ATTR_ENTITY_ID: fan(hass), "percentage": percentage},
        blocking=True,
    )


async def test_speed_from_auto_switches_to_manual_first(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.devices[DEVICE].attributes["A03"] = "01"
    await setup_integration(hass, config_entry)

    await set_percentage(hass, 75)

    assert fake_winix.writes == [(DEVICE, "A03", "02"), (DEVICE, "A04", "03")]
    assert hass.states.get(fan(hass)).attributes["percentage"] == 75
    assert_shows_device(hass, fake_winix)


async def test_actions_that_arrive_together_go_out_one_at_a_time_in_order(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.devices[DEVICE].attributes.update({"A02": "0", "A03": "01", "A07": "0"})
    await setup_integration(hass, config_entry)
    plasmawave = entity_id(hass, "switch", "winix_purifiers_a1b2c3d4e5f6_plasmawave")

    await asyncio.gather(
        hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: plasmawave}, blocking=True),
        set_percentage(hass, 75),
    )

    assert fake_winix.writes == [
        (DEVICE, "A02", "1"),
        (DEVICE, "A03", "02"),
        (DEVICE, "A04", "03"),
        (DEVICE, "A07", "1"),
    ]
    assert hass.states.get(plasmawave).state == STATE_ON
    assert_shows_device(hass, fake_winix)


async def test_failed_write_raises_and_shows_device_state(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail_until_healed(DEVICE, "control", 503)

    with pytest.raises(HomeAssistantError, match="didn't respond"):
        await set_percentage(hass, 100)

    assert hass.states.get(fan(hass)).attributes["percentage"] == 50
    assert_shows_device(hass, fake_winix)


async def test_failure_partway_from_auto_shows_manual_at_old_speed(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.devices[DEVICE].attributes.update({"A03": "01", "A04": "01"})
    await setup_integration(hass, config_entry)
    fake_winix.fail_until_healed(DEVICE, "control:A04", 503)

    with pytest.raises(HomeAssistantError):
        await set_percentage(hass, 75)

    state = hass.states.get(fan(hass))
    assert state.attributes["preset_mode"] is None
    assert state.attributes["percentage"] == 25
    assert_shows_device(hass, fake_winix)


async def test_rate_limited_write_is_not_retried(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail(DEVICE, "control", 429)

    with pytest.raises(HomeAssistantError, match="rate limiting"):
        await set_percentage(hass, 100)

    assert fake_winix.count(DEVICE, "control") == 1
    assert_shows_device(hass, fake_winix)


async def test_rejected_write_is_not_retried(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail(
        DEVICE,
        "control",
        {"headers": {"resultCode": "F100", "resultMessage": "device not connected"}},
    )

    with pytest.raises(HomeAssistantError, match="rejected"):
        await set_percentage(hass, 100)

    assert fake_winix.count(DEVICE, "control") == 1
    assert_shows_device(hass, fake_winix)


async def test_write_is_retried_once_after_a_winix_blip(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail(DEVICE, "control", 503)

    await set_percentage(hass, 100)

    assert fake_winix.count(DEVICE, "control") == 2
    assert hass.states.get(fan(hass)).attributes["percentage"] == 100
    assert_shows_device(hass, fake_winix)


async def test_automation_continues_past_a_failed_write(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail_until_healed(DEVICE, "control", 503)
    after = async_capture_events(hass, "after_purifier")
    script = Script(
        hass,
        cv.SCRIPT_SCHEMA(
            [
                {
                    "action": "fan.set_percentage",
                    "target": {"entity_id": fan(hass)},
                    "data": {"percentage": 100},
                    "continue_on_error": True,
                },
                {"event": "after_purifier"},
            ]
        ),
        "bedtime",
        "winix_purifiers",
    )

    await script.async_run(context=Context())
    await hass.async_block_till_done()

    assert len(after) == 1


async def test_poll_during_a_command_never_shows_a_half_applied_state(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Long wait for the purifier's report so a poll is due while the command is between writes.
    monkeypatch.setattr(
        "custom_components.winix_purifiers.coordinator.CONTROL_SETTINGS",
        ControlSettings(start_delay=0, report_timeout=2 * DEFAULT_SCAN_INTERVAL, check_timeout=0),
    )
    fake_winix.devices[DEVICE].attributes.update({"A03": "01", "A04": "01"})
    await setup_integration(hass, config_entry)
    shown: list[int | None] = []
    hass.bus.async_listen(
        "state_changed",
        lambda event: shown.append(event.data["new_state"].attributes.get("percentage"))
        if event.data["entity_id"] == fan(hass)
        else None,
    )

    polls_before = fake_winix.count(DEVICE, "connection")
    command = asyncio.ensure_future(set_percentage(hass, 75))
    while not fake_winix.writes:
        await asyncio.sleep(0)

    assert fake_winix.writes == [(DEVICE, "A03", "02")]

    # The poll reads manual at the old speed. That is the report the speed was waiting for.
    await tick(hass, freezer, DEFAULT_SCAN_INTERVAL)
    assert fake_winix.count(DEVICE, "connection") == polls_before + 1
    assert fake_winix.writes == [(DEVICE, "A03", "02"), (DEVICE, "A04", "03")]

    await tick(hass, freezer, DEFAULT_SCAN_INTERVAL + 1)
    await command
    await hass.async_block_till_done()

    assert shown and set(shown) == {75}
    assert_shows_device(hass, fake_winix)


async def test_failed_switch_write_raises_and_shows_device_state(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    await setup_integration(hass, config_entry)
    plasmawave = entity_id(hass, "switch", "winix_purifiers_a1b2c3d4e5f6_plasmawave")
    fake_winix.fail_until_healed(DEVICE, "control", 503)

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch", "turn_off", {ATTR_ENTITY_ID: plasmawave}, blocking=True
        )

    assert hass.states.get(plasmawave).state == STATE_ON
