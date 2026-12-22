"""Filter life from each purifier's own filter period."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.winix_purifiers.api import WinixDevice
from custom_components.winix_purifiers.filter_life import filter_life_percent, max_filter_hours

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration
from .fake_winix import FakeMobileApi, FakeWinix

DEVICE = "F6E5D4C3B2A1_officeroom"
MAC = "f6e5d4c3b2a1"


def device(model: str | None = None, user: str | None = None) -> WinixDevice:
    return WinixDevice(
        device_id=DEVICE,
        mac=MAC,
        device_alias="Office",
        model_name="C545",
        model_filter_max_period=model,
        user_filter_max_period=user,
    )


@pytest.mark.parametrize(
    ("model", "user", "expected_hours"),
    [
        pytest.param(None, None, 6480, id="nothing reported: 9 months"),
        pytest.param("12", None, 8640, id="model period"),
        pytest.param("9", "6", 4320, id="shorter period set in the app"),
        pytest.param("9", "12", 6480, id="longer app period is capped at the model's"),
        pytest.param("0", "0", 6480, id="zero means not set"),
        pytest.param("", "abc", 6480, id="unreadable values"),
    ],
)
def test_max_filter_hours(model: str | None, user: str | None, expected_hours: int) -> None:
    assert max_filter_hours(device(model, user)) == expected_hours


@pytest.mark.parametrize(
    ("hours_used", "expected_percent"),
    [
        pytest.param(0, 100, id="unused"),
        pytest.param(2576, 60, id="part used"),
        pytest.param(6480, 0, id="used up"),
        pytest.param(9000, 0, id="past the period"),
    ],
)
def test_filter_life_percent(hours_used: int, expected_percent: int) -> None:
    assert filter_life_percent(device(), hours_used) == expected_percent


@pytest.mark.usefixtures("enable_custom_integrations", "cognito")
@pytest.mark.parametrize(
    ("periods", "expected_life", "expected_alert"),
    [
        pytest.param({}, "7", STATE_ON, id="default period"),
        pytest.param({"modelFilterMaxPeriod": "12"}, "31", STATE_OFF, id="12 month model"),
    ],
)
async def test_filter_entities_use_the_period_winix_reports(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    mobile_api: FakeMobileApi,
    cognito: MagicMock,
    periods: dict[str, str],
    expected_life: str,
    expected_alert: str,
) -> None:
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "A21": "6000"})
    mobile_api.device_list = [
        {"deviceId": DEVICE, "mac": MAC, "deviceAlias": "Office", "modelName": "C545", **periods}
    ]

    await setup_integration(hass, config_entry)

    life = entity_id(hass, "sensor", f"winix_purifiers_{MAC}_filter_life")
    alert = entity_id(hass, "binary_sensor", f"winix_purifiers_{MAC}_filter_replacement")
    assert hass.states.get(life).state == expected_life
    assert hass.states.get(alert).state == expected_alert
