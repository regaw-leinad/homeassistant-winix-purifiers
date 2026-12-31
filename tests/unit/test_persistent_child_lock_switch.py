"""The persistent child lock, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.winix_purifiers.const import DEFAULT_SCAN_INTERVAL, DOMAIN
from custom_components.winix_purifiers.status import PollingSettings

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_live import FakeLive
from .fake_winix import FakeDevice, FakeWinix
from .recordings import recording, replay

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account", "live")

DEVICE = "A1B2C3D4E5F6_diningroom"
UNIQUE_ID = "winix_purifiers_a1b2c3d4e5f6"
PERSISTENT = f"{UNIQUE_ID}_persistent_child_lock"
EARLY_READ = PollingSettings(timedelta(seconds=DEFAULT_SCAN_INTERVAL)).refresh_delay
# What a C710 reports: running in Auto, locked, display at full brightness.
C710_ATTRIBUTES = {
    "A02": "1",
    "A03": "01",
    "A04": "01",
    "A05": "01",
    "A07": "1",
    "A08": "1",
    "A16": "100",
    "A21": "0",
    "S03": "01",
    "S04": "5",
    "S14": "217",
    "S18": "100",
}


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Dining Room", "A1B2C3D4E5F6")]


@pytest.fixture
def purifier(fake_winix: FakeWinix) -> FakeDevice:
    device = fake_winix.add_device(DEVICE, dict(C710_ATTRIBUTES))
    device.clears_child_lock_when_off = True
    return device


def switch(hass: HomeAssistant, key: str) -> str:
    return entity_id(hass, "switch", f"{UNIQUE_ID}_{key}")


def state(hass: HomeAssistant, key: str) -> str:
    return hass.states.get(switch(hass, key)).state


async def turn(hass: HomeAssistant, entity: str, on: bool) -> None:
    domain = entity.split(".")[0]
    await hass.services.async_call(
        domain, "turn_on" if on else "turn_off", {ATTR_ENTITY_ID: entity}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)


def lock_writes(fake_winix: FakeWinix) -> list[str]:
    return [value for _, attribute, value in fake_winix.writes if attribute == "A08"]


async def advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def running(hass: HomeAssistant, entry: MockConfigEntry, persistent: bool) -> None:
    await setup_integration(hass, entry)
    if persistent:
        await turn(hass, switch(hass, "persistent_child_lock"), on=True)


async def test_is_off_until_turned_on(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, purifier: FakeDevice
) -> None:
    await running(hass, live_entry, persistent=False)
    assert state(hass, "persistent_child_lock") == STATE_OFF

    await turn(hass, entity_id(hass, "fan", UNIQUE_ID), on=False)

    assert lock_writes(fake_winix) == []
    assert state(hass, "child_lock") == STATE_OFF


async def test_locks_the_purifier_again_when_it_is_turned_off(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, purifier: FakeDevice
) -> None:
    await running(hass, live_entry, persistent=True)

    await turn(hass, entity_id(hass, "fan", UNIQUE_ID), on=False)

    assert lock_writes(fake_winix) == ["1"]
    assert purifier.attributes["A02"] == "0"
    assert state(hass, "child_lock") == STATE_ON


async def test_stays_locked_through_turning_it_back_on(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, purifier: FakeDevice
) -> None:
    await running(hass, live_entry, persistent=True)
    fan = entity_id(hass, "fan", UNIQUE_ID)

    await turn(hass, fan, on=False)
    await turn(hass, fan, on=True)

    assert lock_writes(fake_winix) == ["1"]
    assert state(hass, "child_lock") == STATE_ON


# The reports a real C710 sent as it was turned off with its child lock on.
async def test_locks_again_on_what_a_real_c710_sent_when_turned_off(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    live: FakeLive,
    fake_winix: FakeWinix,
    purifier: FakeDevice,
    freezer: FrozenDateTimeFactory,
) -> None:
    await running(hass, live_entry, persistent=True)
    at = 0

    for message in recording("c710-power-off-clears-child-lock"):
        purifier.attributes.update(message["payload"]["values"]["attributes"])
        at = await replay(hass, freezer, live, [message], at)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert lock_writes(fake_winix) == ["1"]
    assert state(hass, "child_lock") == STATE_ON


async def test_an_unlock_from_home_assistant_is_kept(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, purifier: FakeDevice
) -> None:
    await running(hass, live_entry, persistent=True)
    fan = entity_id(hass, "fan", UNIQUE_ID)

    await turn(hass, switch(hass, "child_lock"), on=False)
    await turn(hass, fan, on=False)
    await turn(hass, fan, on=True)

    assert lock_writes(fake_winix) == ["0"]
    assert state(hass, "child_lock") == STATE_OFF


async def test_an_unlock_on_the_running_purifier_is_kept(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    live: FakeLive,
    fake_winix: FakeWinix,
    purifier: FakeDevice,
) -> None:
    await running(hass, live_entry, persistent=True)

    purifier.attributes["A08"] = "0"
    live.status(DEVICE, purifier.attributes)
    await hass.async_block_till_done(wait_background_tasks=True)
    await turn(hass, entity_id(hass, "fan", UNIQUE_ID), on=False)

    assert lock_writes(fake_winix) == []
    assert state(hass, "child_lock") == STATE_OFF


async def test_locks_again_when_the_purifier_comes_back_online_unlocked(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    live: FakeLive,
    fake_winix: FakeWinix,
    purifier: FakeDevice,
) -> None:
    await running(hass, live_entry, persistent=True)

    live.presence(DEVICE, connected=False)
    await hass.async_block_till_done(wait_background_tasks=True)
    purifier.attributes["A08"] = "0"
    live.presence(DEVICE, connected=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    live.status(DEVICE, purifier.attributes)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert lock_writes(fake_winix) == ["1"]
    assert state(hass, "child_lock") == STATE_ON


async def test_is_still_on_after_a_restart(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, purifier: FakeDevice
) -> None:
    await running(hass, live_entry, persistent=True)

    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state(hass, "persistent_child_lock") == STATE_ON

    await turn(hass, entity_id(hass, "fan", UNIQUE_ID), on=False)
    assert lock_writes(fake_winix) == ["1"]


async def test_child_lock_can_be_set_while_the_purifier_is_off(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, purifier: FakeDevice
) -> None:
    purifier.attributes.update({"A02": "0", "A08": "0"})
    await running(hass, live_entry, persistent=False)

    await turn(hass, switch(hass, "child_lock"), on=True)

    assert lock_writes(fake_winix) == ["1"]
    assert purifier.attributes["A02"] == "0"
    assert state(hass, "child_lock") == STATE_ON


async def test_tries_again_at_the_next_report_when_winix_fails_the_lock_command(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    live: FakeLive,
    fake_winix: FakeWinix,
    purifier: FakeDevice,
) -> None:
    await running(hass, live_entry, persistent=True)
    fake_winix.fail_until_healed(DEVICE, "control:A08", 503)

    await turn(hass, entity_id(hass, "fan", UNIQUE_ID), on=False)
    assert purifier.attributes["A08"] == "0"

    fake_winix.heal(DEVICE)
    live.status(DEVICE, purifier.attributes)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert purifier.attributes["A08"] == "1"
    assert state(hass, "child_lock") == STATE_ON


async def test_stays_locked_through_an_off_and_on_between_two_polls(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    purifier: FakeDevice,
    freezer: FrozenDateTimeFactory,
) -> None:
    await running(hass, config_entry, persistent=True)
    fan = entity_id(hass, "fan", UNIQUE_ID)
    # The one early read after a command is spent, so only the regular poll reports from here.
    await turn(hass, switch(hass, "plasmawave"), on=False)
    await advance(hass, freezer, EARLY_READ)
    reads = fake_winix.count(DEVICE, "status")

    await turn(hass, fan, on=False)
    await turn(hass, fan, on=True)
    assert fake_winix.count(DEVICE, "status") == reads
    assert purifier.attributes["A08"] == "0"

    await advance(hass, freezer, DEFAULT_SCAN_INTERVAL)

    assert purifier.attributes["A08"] == "1"
    assert state(hass, "persistent_child_lock") == STATE_ON


async def test_it_turns_itself_off_when_its_switch_is_disabled(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, purifier: FakeDevice
) -> None:
    await running(hass, live_entry, persistent=True)
    persistent = switch(hass, "persistent_child_lock")

    er.async_get(hass).async_update_entity(persistent, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await turn(hass, entity_id(hass, "fan", UNIQUE_ID), on=False)

    assert lock_writes(fake_winix) == []

    er.async_get(hass).async_update_entity(persistent, disabled_by=None)
    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(persistent).state == STATE_OFF


async def test_a_purifier_without_a_child_lock_has_no_persistent_child_lock(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, C545_ATTRIBUTES)
    await setup_integration(hass, live_entry)

    registry: Any = er.async_get(hass)
    assert registry.async_get_entity_id("switch", DOMAIN, PERSISTENT) is None
