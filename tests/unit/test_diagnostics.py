"""The diagnostics download."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.winix_purifiers.diagnostics import async_get_config_entry_diagnostics

from .conftest import C545_ATTRIBUTES, setup_integration
from .fake_winix import FakeMobileApi, FakeWinix

DEVICE = "F6E5D4C3B2A1_officeroom"
REDACTED = "**REDACTED**"


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_diagnostics_show_what_the_purifier_reports_without_secrets(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    mobile_api: FakeMobileApi,
    cognito: MagicMock,
) -> None:
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "S06": "02"})
    mobile_api.device_list = [
        {
            "deviceId": DEVICE,
            "mac": "F6E5D4C3B2A1",
            "deviceAlias": "Office",
            "modelName": "C545",
            "modelFilterMaxPeriod": "9",
            "userFilterMaxPeriod": "12",
        }
    ]
    await setup_integration(hass, config_entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)

    [device] = diagnostics["devices"]
    assert "F6E5D4C3B2A1" not in json.dumps(diagnostics)
    assert device["model"] == "C545"
    assert device["mac"] == REDACTED
    assert device["model_filter_max_period"] == "9"
    assert device["user_filter_max_period"] == "12"
    assert device["reported_attributes"] == sorted([*C545_ATTRIBUTES, "S06"])
    assert device["status"]["filter_hours"] == 2576
    assert device["status"]["air_qvalue"] == 108
    assert device["status"]["pm10"] == "02"
    assert diagnostics["config_entry"]["password"] == REDACTED
    assert diagnostics["config_entry"]["refresh_token"] == REDACTED
