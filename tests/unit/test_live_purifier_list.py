"""Purifiers added to and removed from the account, as seen on the live connection.

The message order is what a C545 sent when it was removed, paired again and shared.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_capture_events

from custom_components.winix_purifiers.api import WinixDevice
from custom_components.winix_purifiers.const import (
    DEVICE_REFRESH_COOLDOWN,
    DEVICE_REFRESH_INTERVAL,
    DOMAIN,
)
from custom_components.winix_purifiers.status import LiveSettings

from .conftest import C545_ATTRIBUTES, advance, setup_integration, winix_device
from .fake_live import FakeLive
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "live")

OFFICE = "A1B2C3D4E5F6_office"
OFFICE_MAC = "A1B2C3D4E5F6"
BEDROOM = "F6E5D4C3B2A1_bedroom"
BEDROOM_REPAIRED = "F6E5D4C3B2A1_repaired"
BEDROOM_MAC = "F6E5D4C3B2A1"
KITCHEN = "0A1B2C3D4E5F_kitchen"
COOLDOWN = DEVICE_REFRESH_COOLDOWN.total_seconds()
HOURLY = DEVICE_REFRESH_INTERVAL.total_seconds()
CHECK_IN = LiveSettings().report_interval
NOT_REGISTERED = {
    "statusCode": 200,
    "headers": {"resultCode": "F100", "resultMessage": "device not registered"},
}


@pytest.fixture
def account_devices() -> list[WinixDevice]:
    return [winix_device(OFFICE, "Office", OFFICE_MAC)]


@pytest.fixture(autouse=True)
def purifiers(fake_winix: FakeWinix) -> None:
    for device_id in (OFFICE, BEDROOM, BEDROOM_REPAIRED, KITCHEN):
        fake_winix.add_device(device_id, C545_ATTRIBUTES)


@pytest.fixture
def bedroom(account_devices: list[WinixDevice]) -> WinixDevice:
    """A second purifier on the account from the start."""
    purifier = winix_device(BEDROOM, "Bedroom", BEDROOM_MAC)
    account_devices.append(purifier)
    return purifier


def fan(hass: HomeAssistant, mac: str) -> str | None:
    return er.async_get(hass).async_get_entity_id("fan", DOMAIN, f"winix_purifiers_{mac.lower()}")


def device(hass: HomeAssistant, mac: str) -> dr.DeviceEntry | None:
    devices = list(dr.async_get(hass).devices)
    return next((d for d in devices if (DOMAIN, mac.lower()) in d.identifiers), None)


def reloads(caplog: pytest.LogCaptureFixture) -> int:
    return sum("reloading" in record.getMessage() for record in caplog.records)


async def test_a_purifier_added_to_the_account_shows_up_when_it_first_reports(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    account_devices: list[WinixDevice],
    live: FakeLive,
) -> None:
    await setup_integration(hass, live_entry)
    assert fan(hass, BEDROOM_MAC) is None

    account_devices.append(winix_device(BEDROOM, "Bedroom", BEDROOM_MAC))
    live.status(BEDROOM, C545_ATTRIBUTES)
    await hass.async_block_till_done()

    assert live_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(fan(hass, BEDROOM_MAC)) is not None


async def test_a_purifier_winix_says_is_not_registered_and_no_longer_lists_is_removed(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    account_devices: list[WinixDevice],
    bedroom: WinixDevice,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)
    assert device(hass, BEDROOM_MAC) is not None

    account_devices.remove(bedroom)
    fake_winix.fail_until_healed(BEDROOM, "request", NOT_REGISTERED)
    await advance(hass, freezer, CHECK_IN)

    assert live_entry.state is ConfigEntryState.LOADED
    assert device(hass, BEDROOM_MAC) is None
    assert fan(hass, BEDROOM_MAC) is None
    assert hass.states.get(fan(hass, OFFICE_MAC)) is not None


async def test_a_purifier_only_missing_from_the_list_is_kept_and_keeps_working(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    account_devices: list[WinixDevice],
    bedroom: WinixDevice,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)

    account_devices.remove(bedroom)
    await advance(hass, freezer, HOURLY)

    assert reloads(caplog) == 0
    assert device(hass, BEDROOM_MAC) is not None
    assert hass.states.get(fan(hass, BEDROOM_MAC)).state != STATE_UNAVAILABLE


async def test_a_purifier_winix_says_is_not_registered_but_still_lists_is_kept(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    bedroom: WinixDevice,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)

    fake_winix.fail_until_healed(BEDROOM, "request", NOT_REGISTERED)
    await advance(hass, freezer, CHECK_IN)

    assert reloads(caplog) == 0
    assert device(hass, BEDROOM_MAC) is not None
    assert hass.states.get(fan(hass, BEDROOM_MAC)).state == STATE_UNAVAILABLE


async def test_an_empty_list_removes_nothing_even_for_a_purifier_that_is_not_registered(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    account_devices: list[WinixDevice],
    bedroom: WinixDevice,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)

    account_devices.clear()
    fake_winix.fail_until_healed(BEDROOM, "request", NOT_REGISTERED)
    await advance(hass, freezer, CHECK_IN)
    await advance(hass, freezer, HOURLY)

    assert reloads(caplog) == 0
    assert device(hass, BEDROOM_MAC) is not None
    assert device(hass, OFFICE_MAC) is not None
    assert hass.states.get(fan(hass, OFFICE_MAC)).state != STATE_UNAVAILABLE


async def test_a_purifier_paired_again_keeps_its_device_and_entities(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    account_devices: list[WinixDevice],
    bedroom: WinixDevice,
    fake_winix: FakeWinix,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)
    before = device(hass, BEDROOM_MAC).id
    entity = fan(hass, BEDROOM_MAC)
    registry_events = async_capture_events(hass, dr.EVENT_DEVICE_REGISTRY_UPDATED)

    account_devices.remove(bedroom)
    account_devices.append(winix_device(BEDROOM_REPAIRED, "Bedroom", BEDROOM_MAC))
    fake_winix.fail_until_healed(BEDROOM, "request", NOT_REGISTERED)
    await advance(hass, freezer, CHECK_IN)

    assert [
        event.data["action"] for event in registry_events if event.data["action"] == "remove"
    ] == []
    assert device(hass, BEDROOM_MAC).id == before
    assert fan(hass, BEDROOM_MAC) == entity
    assert hass.states.get(entity).state != STATE_UNAVAILABLE


async def test_reports_from_something_winix_does_not_list_refresh_the_list_once(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)
    mock_account.get_devices.reset_mock()

    for _ in range(3):
        live.status(BEDROOM, C545_ATTRIBUTES)
    await hass.async_block_till_done()
    assert mock_account.get_devices.await_count == 1

    await advance(hass, freezer, COOLDOWN)
    live.status(BEDROOM, C545_ATTRIBUTES)
    await hass.async_block_till_done()

    assert mock_account.get_devices.await_count == 1
    assert live_entry.state is ConfigEntryState.LOADED


async def test_a_second_sighting_waits_for_the_cooldown(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)
    mock_account.get_devices.reset_mock()

    live.status(BEDROOM, C545_ATTRIBUTES)
    await hass.async_block_till_done()
    live.status(KITCHEN, C545_ATTRIBUTES)
    await hass.async_block_till_done()
    assert mock_account.get_devices.await_count == 1

    await advance(hass, freezer, COOLDOWN)
    assert mock_account.get_devices.await_count == 2


async def test_a_purifier_gone_from_the_account_at_startup_is_kept_for_the_user_to_delete(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    account_devices: list[WinixDevice],
    bedroom: WinixDevice,
) -> None:
    await setup_integration(hass, live_entry)

    account_devices.remove(bedroom)
    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done()

    assert device(hass, BEDROOM_MAC) is not None
    assert hass.states.get(fan(hass, BEDROOM_MAC)).state == STATE_UNAVAILABLE
    assert device(hass, OFFICE_MAC) is not None


async def test_an_empty_list_at_startup_drops_nothing(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    mock_account: MagicMock,
    account_devices: list[WinixDevice],
) -> None:
    await setup_integration(hass, live_entry)

    account_devices.clear()
    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done()

    assert device(hass, OFFICE_MAC) is not None
