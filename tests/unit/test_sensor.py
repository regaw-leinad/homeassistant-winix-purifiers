"""Sensors, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

import pytest
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account")

DEVICE = "A1B2C3D4E5F6_livingroom"


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Living Room", "A1B2C3D4E5F6")]


def fan_speed(hass: HomeAssistant) -> str:
    return entity_id(hass, "sensor", "winix_purifiers_a1b2c3d4e5f6_fan_speed")


@pytest.mark.parametrize(
    ("airflow", "expected"),
    [
        pytest.param("06", "12", id="sleep"),
        pytest.param("01", "25", id="low"),
        pytest.param("02", "50", id="medium"),
        pytest.param("03", "75", id="high"),
        pytest.param("05", "100", id="turbo"),
    ],
)
async def test_fan_speed_reports_airflow_as_a_percentage(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    airflow: str,
    expected: str,
) -> None:
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "A04": airflow})

    await setup_integration(hass, config_entry)

    assert hass.states.get(fan_speed(hass)).state == expected


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        pytest.param({"A03": "01", "A04": "01"}, "auto", id="auto"),
        pytest.param({"A03": "01", "A04": "06"}, "auto", id="auto at sleep speed"),
        pytest.param({"A03": "02", "A04": "03"}, "manual", id="manual"),
        pytest.param({"A03": "02", "A04": "06"}, "sleep", id="sleep"),
        pytest.param({"A02": "0"}, STATE_UNKNOWN, id="off"),
    ],
)
async def test_mode_reports_auto_manual_or_sleep(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    attributes: dict[str, str],
    expected: str,
) -> None:
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, **attributes})

    await setup_integration(hass, config_entry)

    mode = entity_id(hass, "sensor", "winix_purifiers_a1b2c3d4e5f6_mode")
    assert hass.states.get(mode).state == expected


async def test_fan_speed_has_no_value_while_off(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "A02": "0"})

    await setup_integration(hass, config_entry)

    assert hass.states.get(fan_speed(hass)).state == STATE_UNKNOWN
