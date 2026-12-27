"""Reading a purifier early after a command while polling, without passing Winix's limit."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.winix_purifiers.const import DEFAULT_SCAN_INTERVAL
from custom_components.winix_purifiers.control_loop import ControlSettings
from custom_components.winix_purifiers.status import PollingSettings
from custom_components.winix_purifiers.status.request_window import RequestWindow

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_winix import Blocked, FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account")

DEVICE = "A1B2C3D4E5F6_livingroom"
SETTINGS = PollingSettings(timedelta(seconds=DEFAULT_SCAN_INTERVAL))
POLL = DEFAULT_SCAN_INTERVAL
EARLY = SETTINGS.refresh_delay


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Living Room", "A1B2C3D4E5F6")]


@pytest.fixture(autouse=True)
def device(fake_winix: FakeWinix) -> None:
    fake_winix.add_device(DEVICE, C545_ATTRIBUTES)


def fan(hass: HomeAssistant) -> str:
    return entity_id(hass, "fan", "winix_purifiers_a1b2c3d4e5f6")


def reads(fake_winix: FakeWinix) -> int:
    return fake_winix.count(DEVICE, "status")


async def advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    """Advance time without waiting on tasks, since a command may still be running."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    for _ in range(50):
        await asyncio.sleep(0)


async def turn(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call("fan", service, {ATTR_ENTITY_ID: fan(hass)}, blocking=True)


async def test_a_command_is_followed_by_an_early_read(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    before = reads(fake_winix)

    await turn(hass, "turn_off")
    await advance(hass, freezer, EARLY - 1)
    assert reads(fake_winix) == before

    await advance(hass, freezer, 1)
    assert reads(fake_winix) == before + 1


async def test_the_regular_poll_restarts_its_wait_after_an_early_read(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    await turn(hass, "turn_off")
    await advance(hass, freezer, EARLY)
    after_early = reads(fake_winix)

    # Home Assistant schedules a poll on a whole second, up to a second early.
    await advance(hass, freezer, POLL - 2)
    assert reads(fake_winix) == after_early

    await advance(hass, freezer, 2)
    assert reads(fake_winix) == after_early + 1


async def test_a_second_command_soon_after_waits_for_the_regular_poll(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    await turn(hass, "turn_off")
    await advance(hass, freezer, EARLY)
    after_early = reads(fake_winix)

    await turn(hass, "turn_on")
    await advance(hass, freezer, EARLY)
    assert reads(fake_winix) == after_early

    await advance(hass, freezer, POLL)
    assert reads(fake_winix) == after_early + 1


async def test_commands_every_few_seconds_stay_under_the_limit(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    read_at: list[float] = []
    seen = reads(fake_winix)

    for second in range(0, 1800, 10):
        await turn(hass, "turn_off" if second % 20 else "turn_on")
        await advance(hass, freezer, 10)
        read_at += [second] * (reads(fake_winix) - seen)
        seen = reads(fake_winix)

    busiest = max(
        sum(1 for at in read_at if start <= at < start + SETTINGS.window) for start in read_at
    )
    assert busiest <= SETTINGS.requests_per_window
    # Regular polls were never held back to make room.
    gaps = [later - earlier for earlier, later in zip(read_at, read_at[1:], strict=False)]
    assert max(gaps) <= POLL


async def test_no_early_read_while_winix_has_the_purifier_blocked(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail(DEVICE, "status", Blocked(retry_after=300))
    await advance(hass, freezer, POLL)
    blocked = fake_winix.count(DEVICE, "connection")

    await turn(hass, "turn_off")
    await advance(hass, freezer, EARLY)

    assert fake_winix.count(DEVICE, "connection") == blocked


async def test_a_command_the_purifier_ignored_is_sent_again_after_the_early_read(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "custom_components.winix_purifiers.coordinator.CONTROL_SETTINGS",
        ControlSettings(start_delay=0, report_timeout=0, check_timeout=60),
    )
    await setup_integration(hass, config_entry)
    fake_winix.devices[DEVICE].drops["A02"] = 1
    power_off = (DEVICE, "A02", "0")

    turn_off = asyncio.ensure_future(turn(hass, "turn_off"))
    await advance(hass, freezer, 0)
    assert fake_winix.writes == [power_off]
    assert fake_winix.devices[DEVICE].attributes["A02"] == "1"

    await advance(hass, freezer, EARLY)
    assert fake_winix.writes == [power_off, power_off]
    assert fake_winix.devices[DEVICE].attributes["A02"] == "0"
    assert hass.states.get(fan(hass)).state == STATE_OFF
    turn_off.cancel()


async def test_unloading_drops_a_pending_early_read(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    await turn(hass, "turn_off")
    before = reads(fake_winix)

    await hass.config_entries.async_unload(config_entry.entry_id)
    await advance(hass, freezer, EARLY)

    assert reads(fake_winix) == before
    assert hass.states.get(fan(hass)).state != STATE_ON


@pytest.mark.parametrize(
    ("interval", "early"),
    [(90, 1), (120, 3), (300, 6), (600, 7), (3600, 7), (60, 0)],
)
def test_early_reads_are_what_the_limit_leaves_after_regular_polls(
    interval: int, early: int
) -> None:
    assert PollingSettings(timedelta(seconds=interval)).early_reads_per_window == early


def test_a_window_with_room_does_not_wait() -> None:
    window = RequestWindow(2, 600, lambda: 0)
    window.record()
    assert window.wait() == 0


def test_a_full_window_waits_until_its_oldest_request_ages_out() -> None:
    clock = [100.0]
    window = RequestWindow(2, 600, lambda: clock[0])
    window.record()
    clock[0] = 150
    window.record()

    clock[0] = 200
    assert window.wait() == 500
    clock[0] = 700
    assert window.wait() == 0


def test_a_window_with_no_room_at_all_never_lets_one_through() -> None:
    assert RequestWindow(0, 600, lambda: 0).wait() > 0
