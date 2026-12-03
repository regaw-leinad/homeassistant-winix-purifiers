"""Fixtures for tests that run the integration inside a real Home Assistant."""

from __future__ import annotations

import time
from collections.abc import Generator
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.winix_purifiers.api import WinixAuthResponse, WinixDevice
from custom_components.winix_purifiers.config_flow import CONF_REFRESH_TOKEN, CONF_USER_ID
from custom_components.winix_purifiers.const import DOMAIN

from .fake_winix import FakeMobileApi, FakeWinix

IDENTITY_ID = "us-east-1:identity-1"

# Attributes a C545 reports, captured from a real device.
C545_ATTRIBUTES = {
    "A02": "1",
    "A03": "02",
    "A04": "02",
    "A05": "01",
    "A07": "1",
    "A21": "2576",
    "S07": "1.1",
    "S08": "108",
    "S14": "218",
}


def winix_device(device_id: str, alias: str, mac: str) -> WinixDevice:
    return WinixDevice(device_id=device_id, mac=mac, device_alias=alias, model_name="C545")


@pytest.fixture(autouse=True)
def no_command_delays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "custom_components.winix_purifiers.api.client.CONTROL_RETRY_DELAY_SECONDS", 0
    )
    monkeypatch.setattr("custom_components.winix_purifiers.fan.COMMAND_DELAY_SECONDS", 0)


@pytest.fixture
def fake_winix(aioclient_mock: AiohttpClientMocker) -> FakeWinix:
    return FakeWinix(aioclient_mock)


@pytest.fixture
def account_devices() -> list[WinixDevice]:
    """Devices getDeviceInfoList returns. Tests add them to fake_winix as needed."""
    return []


@pytest.fixture
def mock_account(account_devices: list[WinixDevice]) -> Generator[MagicMock]:
    """Stand in for the Cognito login and mobile handshake, which run before any device call."""
    account = MagicMock()
    account.identity_id = IDENTITY_ID
    account.auth = auth_response()
    account.get_devices = AsyncMock(side_effect=lambda: list(account_devices))
    with patch(
        "custom_components.winix_purifiers.WinixAccount.from_existing_auth",
        AsyncMock(return_value=account),
    ):
        yield account


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data={
            CONF_USERNAME: "user@example.com",
            CONF_PASSWORD: "password",
            CONF_USER_ID: "user-1",
            CONF_REFRESH_TOKEN: "refresh",
        },
    )


async def setup_integration(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, platform: str, unique_id: str) -> str:
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)
    assert found, f"no {platform} entity with unique_id {unique_id}"
    return found


@pytest.fixture
def mobile_api(aioclient_mock: AiohttpClientMocker) -> FakeMobileApi:
    return FakeMobileApi(aioclient_mock)


def auth_response() -> WinixAuthResponse:
    return WinixAuthResponse(
        user_id="user-1",
        access_token="access",
        id_token="id",
        expires_at=time.time() + 3600,
        refresh_token="refresh",
    )


@pytest.fixture
def cognito(monkeypatch: pytest.MonkeyPatch) -> Generator[MagicMock]:
    """The AWS Cognito calls behind login, so the real account handshake runs against Winix fakes.

    Set .login / .refresh side_effect to make them fail.
    """
    monkeypatch.setattr("custom_components.winix_purifiers.api.auth._LOGIN_RETRY_DELAY_SECONDS", 0)
    calls = MagicMock()
    calls.login.side_effect = lambda username, password: auth_response()
    calls.refresh.side_effect = lambda refresh_token, user_id: auth_response()
    with (
        patch(
            "custom_components.winix_purifiers.api.auth.WinixAuth._do_login",
            side_effect=lambda *a: calls.login(*a),
        ),
        patch(
            "custom_components.winix_purifiers.api.account.WinixAuth.refresh",
            side_effect=lambda *a: calls.refresh(*a),
        ),
        patch(
            "custom_components.winix_purifiers.api.account.WinixAccount._get_identity_id_sync",
            return_value={"IdentityId": IDENTITY_ID},
        ),
    ):
        yield calls
