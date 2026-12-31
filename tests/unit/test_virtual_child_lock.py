"""The virtual child lock, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.winix_purifiers.const import DEFAULT_SCAN_INTERVAL, DOMAIN
from custom_components.winix_purifiers.control_loop import ControlSettings
from custom_components.winix_purifiers.settings_hold import HoldSettings

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_live import FakeLive
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account", "live")

DEVICE = "A1B2C3D4E5F6_livingroom"
UNIQUE_ID = "winix_purifiers_a1b2c3d4e5f6"
LOCK_UNIQUE_ID = f"{UNIQUE_ID}_virtual_child_lock"
# On, in Auto at low speed, PlasmaWave on.
ATTRIBUTES = {**C545_ATTRIBUTES, "A03": "01", "A04": "01"}
QUIET = HoldSettings().quiet
ATTEMPTS = ControlSettings().max_attempts
# Long enough for every retry and the reading after each one.
A_WHILE = 90
POLL = DEFAULT_SCAN_INTERVAL


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Living Room", "A1B2C3D4E5F6")]


@pytest.fixture(autouse=True)
def device(fake_winix: FakeWinix) -> None:
    fake_winix.add_device(DEVICE, ATTRIBUTES)


def lock(hass: HomeAssistant) -> str:
    return entity_id(hass, "switch", LOCK_UNIQUE_ID)


def fan(hass: HomeAssistant) -> str:
    return entity_id(hass, "fan", UNIQUE_ID)


def has_lock(hass: HomeAssistant) -> bool:
    return er.async_get(hass).async_get_entity_id("switch", DOMAIN, LOCK_UNIQUE_ID) is not None


async def turn_lock(hass: HomeAssistant, on: bool) -> None:
    await hass.services.async_call(
        "switch", "turn_on" if on else "turn_off", {ATTR_ENTITY_ID: lock(hass)}, blocking=True
    )


async def set_percentage(hass: HomeAssistant, percentage: int) -> None:
    await hass.services.async_call(
        "fan",
        "set_percentage",
        {ATTR_ENTITY_ID: fan(hass), "percentage": percentage},
        blocking=True,
    )


async def set_preset(hass: HomeAssistant, preset: str) -> None:
    await hass.services.async_call(
        "fan", "set_preset_mode", {ATTR_ENTITY_ID: fan(hass), "preset_mode": preset}, blocking=True
    )


async def wait(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def pass_time(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: int) -> None:
    """A second at a time, for commands that are still waiting on a reading."""
    for _ in range(seconds):
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed(hass)
        for _ in range(50):
            await asyncio.sleep(0)


async def press(hass: HomeAssistant, fake_winix: FakeWinix, **attributes: str) -> None:
    """Someone changes settings on the purifier or in the Winix app."""
    purifier = fake_winix.devices[DEVICE]
    purifier.attributes.update(attributes)
    fake_winix.publish_status(purifier)
    await hass.async_block_till_done()


def attributes(fake_winix: FakeWinix) -> dict[str, str]:
    return fake_winix.devices[DEVICE].attributes


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.levelname == "WARNING" and "virtual child lock" in r.getMessage()
    ]


@pytest.fixture
def reads_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every command is checked against a fresh reading, so a dropped one is noticed."""
    monkeypatch.setattr(
        "custom_components.winix_purifiers.coordinator.CONTROL_SETTINGS",
        ControlSettings(start_delay=0, report_timeout=0),
    )


@pytest.fixture
async def locked(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    enable_custom_integrations: None,
    mock_account: Any,
    live: FakeLive,
) -> None:
    """The integration set up with the lock on."""
    await setup_integration(hass, live_entry)
    await turn_lock(hass, True)


async def test_a_purifier_without_a_child_lock_gets_the_switch_turned_off(
    hass: HomeAssistant, live_entry: MockConfigEntry
) -> None:
    await setup_integration(hass, live_entry)

    assert hass.states.get(lock(hass)).state == STATE_OFF
    assert er.async_get(hass).async_get(lock(hass)).translation_key == "virtual_child_lock"


async def test_a_purifier_with_a_child_lock_does_not_get_the_switch(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, {**ATTRIBUTES, "A08": "0"})

    await setup_integration(hass, live_entry)

    assert not has_lock(hass)
    assert er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{UNIQUE_ID}_child_lock")


async def test_the_switch_waits_until_the_purifier_has_said_what_it_has(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_winix.devices[DEVICE].connected = False
    await setup_integration(hass, config_entry)
    assert not has_lock(hass)

    fake_winix.devices[DEVICE].connected = True
    await wait(hass, freezer, POLL)

    assert hass.states.get(lock(hass)).state == STATE_OFF


async def test_a_late_purifier_with_a_child_lock_never_gets_the_switch(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_winix.add_device(DEVICE, {**ATTRIBUTES, "A08": "0"}).connected = False
    await setup_integration(hass, config_entry)

    fake_winix.devices[DEVICE].connected = True
    await wait(hass, freezer, POLL)

    assert not has_lock(hass)
    assert er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{UNIQUE_ID}_child_lock")


@pytest.mark.usefixtures("locked")
async def test_turning_it_on_sends_nothing(hass: HomeAssistant, fake_winix: FakeWinix) -> None:
    assert hass.states.get(lock(hass)).state == STATE_ON
    assert fake_winix.writes == []


@pytest.mark.usefixtures("locked")
async def test_a_press_is_put_back_after_the_quiet_time(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A07="0")
    await wait(hass, freezer, QUIET - 1)
    assert fake_winix.writes == []

    await wait(hass, freezer, 1)

    assert fake_winix.writes == [(DEVICE, "A07", "1")]
    assert attributes(fake_winix) == ATTRIBUTES
    assert hass.states.get(lock(hass)).state == STATE_ON


@pytest.mark.usefixtures("locked")
async def test_a_burst_of_presses_is_put_back_once(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A03="02", A04="01")
    await wait(hass, freezer, QUIET - 1)
    await press(hass, fake_winix, A04="02")
    await wait(hass, freezer, QUIET - 1)
    await press(hass, fake_winix, A04="03", A07="0")
    await wait(hass, freezer, QUIET - 1)
    assert fake_winix.writes == []

    await wait(hass, freezer, QUIET)

    assert fake_winix.writes == [(DEVICE, "A03", "01"), (DEVICE, "A07", "1")]
    await wait(hass, freezer, QUIET * 3)
    assert len(fake_winix.writes) == 2


@pytest.mark.usefixtures("locked")
async def test_a_purifier_turned_off_is_turned_back_on_as_it_was(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A02="0", A07="0")
    await wait(hass, freezer, QUIET)

    assert fake_winix.writes[0] == (DEVICE, "A02", "1")
    assert attributes(fake_winix) == ATTRIBUTES
    assert hass.states.get(fan(hass)).state == STATE_ON


@pytest.mark.usefixtures("locked")
async def test_the_purifier_changing_its_own_speed_in_auto_is_left_alone(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A04="05")
    await wait(hass, freezer, QUIET * 2)

    assert fake_winix.writes == []
    assert attributes(fake_winix)["A04"] == "05"


@pytest.mark.usefixtures("locked")
async def test_a_c545_going_to_sleep_in_the_dark_and_waking_up_is_left_alone(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    """What a C545 in auto reported with its light sensor covered for 136 s, then uncovered."""
    await press(hass, fake_winix, A04="06", A07="0")
    await wait(hass, freezer, 136)
    assert fake_winix.writes == []
    assert hass.states.get(fan(hass)).attributes["preset_mode"] == "Auto"

    await press(hass, fake_winix, A04="01", A07="1")
    await wait(hass, freezer, QUIET * 2)

    assert fake_winix.writes == []
    assert attributes(fake_winix) == ATTRIBUTES


@pytest.mark.usefixtures("locked")
async def test_a_mode_press_on_a_sleeping_purifier_is_put_back(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A04="06", A07="0")
    await wait(hass, freezer, QUIET * 2)
    await press(hass, fake_winix, A03="02")
    await wait(hass, freezer, QUIET)

    assert fake_winix.writes == [(DEVICE, "A03", "01")]


def activity(hass: HomeAssistant) -> str | None:
    return er.async_get(hass).async_get_entity_id("event", DOMAIN, f"{LOCK_UNIQUE_ID}_activity")


@pytest.mark.usefixtures("locked")
async def test_a_put_back_fires_the_activity_event_with_what_was_put_back(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    assert hass.states.get(activity(hass)).state == STATE_UNKNOWN

    await press(hass, fake_winix, A03="02", A07="0")
    await wait(hass, freezer, QUIET)

    state = hass.states.get(activity(hass))
    assert state.state != STATE_UNKNOWN
    assert state.attributes["event_type"] == "put_back"
    assert state.attributes["settings"] == ["mode", "plasmawave"]


@pytest.mark.usefixtures("locked")
async def test_every_put_back_is_its_own_activity_event(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A07="0")
    await wait(hass, freezer, QUIET)
    first = hass.states.get(activity(hass)).state

    await wait(hass, freezer, QUIET * 2)
    await press(hass, fake_winix, A03="02")
    await wait(hass, freezer, QUIET)

    state = hass.states.get(activity(hass))
    assert state.state != first
    assert state.attributes["settings"] == ["mode"]


@pytest.mark.usefixtures("locked")
async def test_what_the_purifier_does_on_its_own_is_not_activity(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A04="06", A07="0")
    await wait(hass, freezer, QUIET * 2)

    assert hass.states.get(activity(hass)).state == STATE_UNKNOWN


async def test_a_purifier_with_a_child_lock_has_no_activity_event(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, {**ATTRIBUTES, "A08": "0"})

    await setup_integration(hass, live_entry)

    assert activity(hass) is None


async def test_presses_are_left_alone_while_it_is_off(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)

    await press(hass, fake_winix, A02="0")
    await wait(hass, freezer, QUIET * 2)

    assert fake_winix.writes == []


@pytest.mark.usefixtures("locked")
async def test_turning_it_off_stops_a_put_back_that_was_waiting(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A07="0")
    await turn_lock(hass, False)
    await wait(hass, freezer, QUIET * 2)

    assert fake_winix.writes == []
    assert hass.states.get(lock(hass)).state == STATE_OFF


@pytest.mark.usefixtures("locked")
async def test_a_change_made_in_home_assistant_becomes_what_is_kept(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await set_percentage(hass, 75)
    await wait(hass, freezer, QUIET * 2)
    assert fake_winix.writes == [(DEVICE, "A03", "02"), (DEVICE, "A04", "03")]

    await press(hass, fake_winix, A04="01")
    await wait(hass, freezer, QUIET)

    assert fake_winix.writes[2:] == [(DEVICE, "A04", "03")]


@pytest.mark.usefixtures("locked")
async def test_a_change_made_in_home_assistant_replaces_a_put_back_that_was_waiting(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A07="0")
    await set_percentage(hass, 75)
    await wait(hass, freezer, QUIET * 2)

    assert fake_winix.writes == [(DEVICE, "A03", "02"), (DEVICE, "A04", "03")]
    assert attributes(fake_winix)["A07"] == "0"


async def test_settings_asked_for_together_with_it_are_what_is_kept(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)

    await asyncio.gather(set_percentage(hass, 75), turn_lock(hass, True))
    await wait(hass, freezer, QUIET * 2)
    assert fake_winix.writes == [(DEVICE, "A03", "02"), (DEVICE, "A04", "03")]

    await press(hass, fake_winix, A03="01", A04="01")
    await wait(hass, freezer, QUIET)

    assert fake_winix.writes[2:] == [(DEVICE, "A03", "02"), (DEVICE, "A04", "03")]


async def test_a_press_seen_by_polling_is_put_back(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    await turn_lock(hass, True)

    attributes(fake_winix)["A07"] = "0"
    await wait(hass, freezer, POLL)
    assert fake_winix.writes == []

    await wait(hass, freezer, QUIET)

    assert fake_winix.writes == [(DEVICE, "A07", "1")]


async def test_sleep_then_auto_between_two_polls_leaves_plasmawave_on(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    await turn_lock(hass, True)

    await set_preset(hass, "Sleep")
    await set_preset(hass, "Auto")
    await wait(hass, freezer, QUIET)
    await wait(hass, freezer, POLL)
    await wait(hass, freezer, QUIET)

    assert (DEVICE, "A07", "0") not in fake_winix.writes
    assert attributes(fake_winix) == ATTRIBUTES


async def test_sleep_then_a_speed_between_two_polls_leaves_plasmawave_on(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    await turn_lock(hass, True)

    await set_preset(hass, "Sleep")
    await set_percentage(hass, 50)
    await wait(hass, freezer, QUIET)
    await wait(hass, freezer, POLL)
    await wait(hass, freezer, QUIET)

    assert (DEVICE, "A07", "0") not in fake_winix.writes
    assert attributes(fake_winix)["A07"] == "1"


@pytest.mark.usefixtures("locked")
async def test_a_purifier_kept_in_sleep_is_put_back_to_sleep_without_plasmawave(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    await set_preset(hass, "Sleep")
    await wait(hass, freezer, QUIET * 2)
    fake_winix.writes.clear()

    await press(hass, fake_winix, A02="0", A03="01")
    await wait(hass, freezer, QUIET)

    assert fake_winix.writes == [(DEVICE, "A02", "1"), (DEVICE, "A03", "02")]
    assert attributes(fake_winix)["A07"] == "0"


@pytest.mark.usefixtures("locked")
async def test_nothing_is_sent_while_the_purifier_is_offline(
    hass: HomeAssistant, fake_winix: FakeWinix, live: FakeLive, freezer: FrozenDateTimeFactory
) -> None:
    await press(hass, fake_winix, A07="0")
    live.presence(DEVICE, connected=False)
    await wait(hass, freezer, QUIET * 2)

    assert hass.states.get(lock(hass)).state == STATE_UNAVAILABLE
    assert fake_winix.writes == []

    live.presence(DEVICE, connected=True)
    await press(hass, fake_winix)
    await wait(hass, freezer, QUIET)

    assert fake_winix.writes == [(DEVICE, "A07", "1")]


@pytest.mark.usefixtures("reads_back", "locked")
async def test_a_setting_the_purifier_will_not_take_is_tried_twice_then_kept_as_it_is(
    hass: HomeAssistant,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_winix.devices[DEVICE].drops["A07"] = 1000
    await press(hass, fake_winix, A07="0")

    await pass_time(hass, freezer, A_WHILE)

    assert fake_winix.writes == [(DEVICE, "A07", "1")] * ATTEMPTS * 2
    assert sorted(warnings(caplog)) == [
        "Living Room: virtual child lock could not put back plasmawave, "
        "keeping what the purifier reports",
        "Living Room: virtual child lock could not put settings back: plasmawave stayed at 0",
        "Living Room: virtual child lock could not put settings back: plasmawave stayed at 0",
    ]
    assert hass.states.get(lock(hass)).state == STATE_ON

    fake_winix.devices[DEVICE].drops.clear()
    await press(hass, fake_winix, A07="1")
    await pass_time(hass, freezer, A_WHILE)
    assert fake_winix.writes[ATTEMPTS * 2 :] == [(DEVICE, "A07", "0")]


@pytest.mark.usefixtures("reads_back", "locked")
async def test_a_command_the_purifier_drops_is_sent_again(
    hass: HomeAssistant,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_winix.devices[DEVICE].drops["A03"] = 1
    await press(hass, fake_winix, A03="02", A07="0")

    await pass_time(hass, freezer, A_WHILE)

    assert sorted(fake_winix.writes) == [
        (DEVICE, "A03", "01"),
        (DEVICE, "A03", "01"),
        (DEVICE, "A07", "1"),
    ]
    assert attributes(fake_winix) == ATTRIBUTES
    assert warnings(caplog) == []


@pytest.mark.usefixtures("reads_back", "locked")
async def test_a_put_back_that_fails_is_tried_again_and_lands_the_second_time(
    hass: HomeAssistant,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_winix.devices[DEVICE].drops["A07"] = ATTEMPTS
    await press(hass, fake_winix, A07="0")

    await pass_time(hass, freezer, A_WHILE)

    assert fake_winix.writes == [(DEVICE, "A07", "1")] * (ATTEMPTS + 1)
    assert attributes(fake_winix) == ATTRIBUTES
    assert len(warnings(caplog)) == 1
    assert "could not put settings back" in warnings(caplog)[0]

    await press(hass, fake_winix, A02="0")
    await pass_time(hass, freezer, A_WHILE)
    assert attributes(fake_winix) == ATTRIBUTES


@pytest.mark.usefixtures("reads_back", "locked")
async def test_power_dropped_while_turning_back_on_still_ends_as_it_was(
    hass: HomeAssistant, fake_winix: FakeWinix, freezer: FrozenDateTimeFactory
) -> None:
    fake_winix.devices[DEVICE].drops.update(A02=1, A07=1)
    await press(hass, fake_winix, A02="0", A07="0")

    await pass_time(hass, freezer, A_WHILE)

    assert attributes(fake_winix) == ATTRIBUTES
    assert fake_winix.writes.count((DEVICE, "A02", "1")) == 2


@pytest.mark.usefixtures("locked")
async def test_a_winix_outage_does_not_make_it_give_up(
    hass: HomeAssistant,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_winix.fail_until_healed(DEVICE, "control", 500)
    await press(hass, fake_winix, A07="0")
    for _ in range(4):
        await wait(hass, freezer, QUIET)

    assert fake_winix.writes == []
    assert sum("could not put settings back: HTTP 500" in w for w in warnings(caplog)) == 4
    assert not any("keeping what the purifier reports" in w for w in warnings(caplog))

    fake_winix.heal(DEVICE)
    await wait(hass, freezer, QUIET)

    assert fake_winix.writes == [(DEVICE, "A07", "1")]
    assert attributes(fake_winix) == ATTRIBUTES


@pytest.mark.usefixtures("locked")
async def test_a_long_winix_outage_makes_it_rest_instead_of_hammering(
    hass: HomeAssistant,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = HoldSettings()
    fake_winix.fail_until_healed(DEVICE, "control", 500)
    await press(hass, fake_winix, A07="0")
    for _ in range(settings.max_restores * 3):
        await wait(hass, freezer, QUIET)

    tries = sum("could not put settings back" in w for w in warnings(caplog))
    assert tries == settings.max_restores
    assert sum("resting" in w for w in warnings(caplog)) == 1

    fake_winix.heal(DEVICE)
    await pass_time(hass, freezer, int(settings.window))

    assert attributes(fake_winix) == ATTRIBUTES


@pytest.mark.usefixtures("locked")
async def test_it_turns_itself_off_when_its_switch_is_disabled(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    er.async_get(hass).async_update_entity(lock(hass), disabled_by=er.RegistryEntryDisabler.USER)
    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done()

    await press(hass, fake_winix, A07="0")
    await wait(hass, freezer, QUIET * 2)
    assert fake_winix.writes == []

    er.async_get(hass).async_update_entity(lock(hass), disabled_by=None)
    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(lock(hass)).state == STATE_OFF


async def test_a_lock_saved_for_a_purifier_with_a_child_lock_of_its_own_is_dropped(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    key = f"{DOMAIN}.{live_entry.entry_id}.holds"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"a1b2c3d4e5f6": {"held": {"power": "1", "mode": "01", "plasmawave": "1"}}},
    }
    fake_winix.add_device(DEVICE, {**ATTRIBUTES, "A08": "0"})
    await setup_integration(hass, live_entry)

    await press(hass, fake_winix, A07="0")
    await wait(hass, freezer, QUIET * 2)

    assert fake_winix.writes == []
    assert hass_storage[key]["data"] == {}


async def test_a_saved_lock_waits_for_a_purifier_that_is_offline_at_startup(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    key = f"{DOMAIN}.{config_entry.entry_id}.holds"
    held = {"power": "1", "mode": "01", "airflow": "01", "plasmawave": "1"}
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"a1b2c3d4e5f6": {"held": held}},
    }
    fake_winix.devices[DEVICE].connected = False
    await setup_integration(hass, config_entry)

    fake_winix.devices[DEVICE].connected = True
    attributes(fake_winix)["A07"] = "0"
    await wait(hass, freezer, POLL)
    assert hass.states.get(lock(hass)).state == STATE_ON

    await wait(hass, freezer, POLL)
    await wait(hass, freezer, QUIET)
    assert attributes(fake_winix) == ATTRIBUTES


@pytest.mark.usefixtures("locked")
async def test_it_is_still_on_with_the_same_settings_after_a_reload(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(lock(hass)).state == STATE_ON

    await press(hass, fake_winix, A07="0")
    await wait(hass, freezer, QUIET)

    assert fake_winix.writes == [(DEVICE, "A07", "1")]


@pytest.mark.usefixtures("locked")
async def test_a_press_made_while_home_assistant_was_down_is_put_back(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await hass.config_entries.async_unload(live_entry.entry_id)
    attributes(fake_winix)["A07"] = "0"
    await hass.config_entries.async_setup(live_entry.entry_id)
    await hass.async_block_till_done()

    await wait(hass, freezer, QUIET)

    assert fake_winix.writes == [(DEVICE, "A07", "1")]


@pytest.mark.usefixtures("locked")
async def test_what_it_keeps_is_saved(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    await wait(hass, freezer, 5)

    saved = hass_storage[f"{DOMAIN}.{live_entry.entry_id}.holds"]["data"]
    assert saved == {
        "a1b2c3d4e5f6": {"held": {"power": "1", "mode": "01", "airflow": "01", "plasmawave": "1"}}
    }


@pytest.mark.usefixtures("locked")
async def test_turned_off_stays_off_after_a_reload(
    hass: HomeAssistant, live_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    await turn_lock(hass, False)

    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(lock(hass)).state == STATE_OFF
    assert hass_storage[f"{DOMAIN}.{live_entry.entry_id}.holds"]["data"] == {}


@pytest.mark.usefixtures("locked")
async def test_removing_the_integration_removes_what_was_saved(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    await wait(hass, freezer, 5)

    await hass.config_entries.async_remove(live_entry.entry_id)
    await hass.async_block_till_done()

    assert f"{DOMAIN}.{live_entry.entry_id}.holds" not in hass_storage


async def test_each_purifier_has_its_own_lock(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    account_devices: list,
) -> None:
    office = "F6E5D4C3B2A1_officeroom"
    account_devices.append(winix_device(office, "Office", "F6E5D4C3B2A1"))
    fake_winix.add_device(office, ATTRIBUTES)
    await setup_integration(hass, live_entry)
    await turn_lock(hass, True)

    fake_winix.devices[office].attributes["A07"] = "0"
    fake_winix.publish_status(fake_winix.devices[office])
    await wait(hass, freezer, QUIET * 2)

    assert fake_winix.writes == []
    office_lock = entity_id(hass, "switch", "winix_purifiers_f6e5d4c3b2a1_virtual_child_lock")
    assert hass.states.get(office_lock).state == STATE_OFF
