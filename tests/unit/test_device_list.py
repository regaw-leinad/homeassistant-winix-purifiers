"""The purifier list after startup, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.winix_purifiers.api import UpstreamUnavailableError, WinixDevice
from custom_components.winix_purifiers.const import DEVICE_REFRESH_INTERVAL, DOMAIN

from .conftest import C545_ATTRIBUTES, advance, entity_id, setup_integration, winix_device
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

OFFICE = "A1B2C3D4E5F6_office"
OFFICE_MAC = "A1B2C3D4E5F6"
BEDROOM = "F6E5D4C3B2A1_bedroom"
BEDROOM_MAC = "F6E5D4C3B2A1"
REFRESH_SECONDS = DEVICE_REFRESH_INTERVAL.total_seconds()


@pytest.fixture
def account_devices() -> list[WinixDevice]:
    return [winix_device(OFFICE, "Office", OFFICE_MAC)]


@pytest.fixture(autouse=True)
def purifiers(fake_winix: FakeWinix) -> None:
    fake_winix.add_device(OFFICE, C545_ATTRIBUTES)
    fake_winix.add_device(BEDROOM, C545_ATTRIBUTES)


def fan_unique_id(mac: str) -> str:
    return f"winix_purifiers_{mac.lower()}"


def filter_life(hass: HomeAssistant) -> str:
    return hass.states.get(
        entity_id(hass, "sensor", f"{fan_unique_id(OFFICE_MAC)}_filter_life")
    ).state


@pytest.mark.usefixtures("mock_account")
async def test_purifier_added_to_the_account_shows_up(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    account_devices: list[WinixDevice],
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("fan", DOMAIN, fan_unique_id(BEDROOM_MAC)) is None

    account_devices.append(winix_device(BEDROOM, "Bedroom", BEDROOM_MAC))
    await advance(hass, freezer, REFRESH_SECONDS)

    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(entity_id(hass, "fan", fan_unique_id(BEDROOM_MAC))) is not None


@pytest.mark.usefixtures("mock_account")
async def test_purifier_renamed_in_the_winix_app_is_renamed(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    account_devices: list[WinixDevice],
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)

    account_devices[0] = replace(account_devices[0], device_alias="Den")
    await advance(hass, freezer, REFRESH_SECONDS)

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), config_entry.entry_id)
    assert [device.name for device in devices] == ["Den"]


@pytest.mark.usefixtures("mock_account")
async def test_filter_period_changed_in_the_winix_app_changes_filter_life(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    account_devices: list[WinixDevice],
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    assert filter_life(hass) == "60"

    account_devices[0] = replace(account_devices[0], user_filter_max_period="6")
    await advance(hass, freezer, REFRESH_SECONDS)

    assert filter_life(hass) == "40"


async def test_winix_outage_during_a_refresh_changes_nothing(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_account: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    mock_account.get_devices.side_effect = UpstreamUnavailableError("HTTP 503")

    await advance(hass, freezer, REFRESH_SECONDS)

    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(entity_id(hass, "fan", fan_unique_id(OFFICE_MAC))) is not None
    assert filter_life(hass) == "60"


@pytest.mark.parametrize("product_group", ["Deh01", "Acn01"])
@pytest.mark.usefixtures("mock_account")
async def test_a_winix_device_that_is_not_a_purifier_is_left_out(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    account_devices: list[WinixDevice],
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    product_group: str,
) -> None:
    other = replace(winix_device(BEDROOM, "Basement", BEDROOM_MAC), product_group=product_group)
    account_devices.append(other)

    await setup_integration(hass, config_entry)
    await advance(hass, freezer, REFRESH_SECONDS)

    registry = er.async_get(hass)
    assert registry.async_get_entity_id("fan", DOMAIN, fan_unique_id(BEDROOM_MAC)) is None
    assert hass.states.get(entity_id(hass, "fan", fan_unique_id(OFFICE_MAC))) is not None
    assert "Skipping Basement" in caplog.text
    assert "reloading" not in caplog.text


@pytest.mark.parametrize("product_group", ["Air01", "AIir11", ""])
@pytest.mark.usefixtures("mock_account")
async def test_every_purifier_group_is_added(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    account_devices: list[WinixDevice],
    product_group: str,
) -> None:
    account_devices[0] = replace(account_devices[0], product_group=product_group)

    await setup_integration(hass, config_entry)

    assert hass.states.get(entity_id(hass, "fan", fan_unique_id(OFFICE_MAC))) is not None
