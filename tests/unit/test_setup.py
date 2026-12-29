"""Setup, login and config flow, run in a real Home Assistant against fake Winix APIs."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import TextSelectorType
from pytest_homeassistant.common import MockConfigEntry

from custom_components.winix_purifiers.api import RefreshTokenExpiredError
from custom_components.winix_purifiers.const import (
    DEFAULT_SCAN_INTERVAL,
    DEVICE_REFRESH_INTERVAL,
    DOMAIN,
)

from .conftest import C545_ATTRIBUTES, advance, entity_id, setup_integration, winix_device
from .fake_winix import FakeMobileApi, FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

DEVICE = "F6E5D4C3B2A1_officeroom"
MAC = "F6E5D4C3B2A1"

WRONG_PASSWORD = ClientError(
    {"Error": {"Code": "NotAuthorizedException", "Message": "Incorrect username or password."}},
    "RespondToAuthChallenge",
)
COGNITO_DOWN = EndpointConnectionError(endpoint_url="https://cognito-idp.us-east-1.amazonaws.com/")


@pytest.fixture(autouse=True)
def device(fake_winix: FakeWinix, mobile_api: FakeMobileApi) -> None:
    fake_winix.add_device(DEVICE, C545_ATTRIBUTES)
    mobile_api.device_list = [
        {"deviceId": DEVICE, "mac": MAC, "deviceAlias": "Office", "modelName": "C545"}
    ]


async def test_the_models_levels_come_from_winixs_catalog(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    mobile_api: FakeMobileApi,
    fake_winix: FakeWinix,
) -> None:
    mobile_api.device_list[0]["modelId"] = "C610"
    mobile_api.model_groups = [
        {
            "modelInfoList": [
                {
                    "modelId": "C610",
                    "controlInfoList": [
                        {
                            "attrId": "A05",
                            "attrVal": "01:좋음/02:보통/03:나쁨/04:매우나쁨",
                            "attrEval": "01:Good/02:Fair/03:Poor/04:Very Poor",
                        }
                    ],
                    "sensorInfoList": None,
                }
            ]
        }
    ]
    fake_winix.devices[DEVICE].attributes["A05"] = "02"

    await setup_integration(hass, config_entry)

    air_quality = entity_id(hass, "sensor", f"winix_purifiers_{MAC.lower()}_air_quality_level")
    assert hass.states.get(air_quality).state == "average"


async def test_a_dehumidifier_winix_lists_is_not_set_up(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    mobile_api: FakeMobileApi,
) -> None:
    mobile_api.device_list.append(
        {
            "deviceId": "0A0B0C0D0E0F_basement",
            "mac": "0A0B0C0D0E0F",
            "deviceAlias": "Basement",
            "modelName": "DXTU160",
            "productGroup": "Deh01",
        }
    )

    await setup_integration(hass, config_entry)

    registry = er.async_get(hass)
    assert registry.async_get_entity_id("fan", DOMAIN, "winix_purifiers_0a0b0c0d0e0f") is None
    assert registry.async_get_entity_id("fan", DOMAIN, f"winix_purifiers_{MAC.lower()}")


def reauth_flows(hass: HomeAssistant) -> list:
    return [
        flow
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        if flow["context"]["source"] == "reauth"
    ]


async def test_setup_logs_in_and_lists_devices(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    mobile_api: FakeMobileApi,
) -> None:
    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert mobile_api.calls == [
        "registerUser",
        "init",
        "checkAccessToken",
        "getDeviceInfoList",
        "getAllModelGroupInfoList",
    ]
    assert (
        hass.states.get(entity_id(hass, "fan", f"winix_purifiers_{MAC.lower()}")).state == STATE_ON
    )


async def test_wrong_password_asks_to_reauthenticate_without_retrying(
    hass: HomeAssistant, config_entry: MockConfigEntry, cognito: MagicMock
) -> None:
    cognito.refresh.side_effect = RefreshTokenExpiredError("expired")
    cognito.login.side_effect = WRONG_PASSWORD

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    assert len(reauth_flows(hass)) == 1
    assert cognito.login.call_count == 1


@pytest.mark.parametrize(
    ("break_winix"),
    [
        pytest.param(
            lambda cognito, mobile: setattr(cognito.login, "side_effect", COGNITO_DOWN),
            id="cognito-unreachable",
        ),
        pytest.param(
            lambda cognito, mobile: mobile.fail("registerUser", 503, b"Service Unavailable"),
            id="mobile-api-503",
        ),
    ],
)
async def test_winix_outage_at_boot_retries_instead_of_asking_for_password(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    mobile_api: FakeMobileApi,
    break_winix,
) -> None:
    cognito.refresh.side_effect = RefreshTokenExpiredError("expired")
    break_winix(cognito, mobile_api)

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert reauth_flows(hass) == []


@pytest.mark.parametrize(
    ("code", "message"), [("900", "MULTI LOGIN"), ("400", "The user is not valid.")]
)
async def test_session_taken_over_elsewhere_logs_in_again(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    mobile_api: FakeMobileApi,
    code: str,
    message: str,
) -> None:
    mobile_api.fail("getDeviceInfoList", 400, {"resultCode": code, "resultMessage": message})

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert cognito.refresh.call_count == 1
    assert cognito.login.call_count == 1
    assert mobile_api.calls.count("getDeviceInfoList") == 2


async def test_session_taken_over_while_running_logs_in_again(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    mobile_api: FakeMobileApi,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    mobile_api.fail("getDeviceInfoList", 400, {"resultCode": "900", "resultMessage": "MULTI LOGIN"})

    await advance(hass, freezer, DEVICE_REFRESH_INTERVAL.total_seconds())

    assert config_entry.state is ConfigEntryState.LOADED
    assert cognito.login.call_count == 1
    assert reauth_flows(hass) == []


async def test_password_changed_while_running_asks_to_reauthenticate(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    cognito.refresh.side_effect = RefreshTokenExpiredError("expired")
    cognito.login.side_effect = WRONG_PASSWORD

    await advance(hass, freezer, DEVICE_REFRESH_INTERVAL.total_seconds())

    assert config_entry.state is ConfigEntryState.LOADED
    assert len(reauth_flows(hass)) == 1
    assert (
        hass.states.get(entity_id(hass, "fan", f"winix_purifiers_{MAC.lower()}")).state == STATE_ON
    )


async def test_unexpected_device_list_error_retries_setup(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    mobile_api: FakeMobileApi,
) -> None:
    mobile_api.fail("getDeviceInfoList", 400, b"not encrypted")

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert cognito.login.call_count == 0


@pytest.mark.usefixtures("mock_account")
@pytest.mark.parametrize("account_devices", [[winix_device(DEVICE, "Office", MAC)]])
async def test_device_offline_at_boot_gets_its_model_entities_once_it_answers(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_winix.devices[DEVICE].connected = False

    await setup_integration(hass, config_entry)

    registry = er.async_get(hass)
    plasmawave_id = f"winix_purifiers_{MAC.lower()}_plasmawave"
    assert registry.async_get_entity_id("switch", DOMAIN, plasmawave_id) is None
    assert hass.states.get(entity_id(hass, "fan", f"winix_purifiers_{MAC.lower()}")).state == (
        STATE_UNAVAILABLE
    )
    assert fake_winix.count(DEVICE, "status") == 0

    fake_winix.devices[DEVICE].connected = True
    await advance(hass, freezer, DEFAULT_SCAN_INTERVAL)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(entity_id(hass, "switch", plasmawave_id)).state == STATE_ON


@pytest.mark.parametrize(
    ("login_error", "expected"),
    [(WRONG_PASSWORD, "invalid_auth"), (COGNITO_DOWN, "cannot_connect")],
)
async def test_config_flow_tells_a_wrong_password_from_an_outage(
    hass: HomeAssistant, cognito: MagicMock, login_error: Exception, expected: str
) -> None:
    cognito.login.side_effect = login_error

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "user@example.com", CONF_PASSWORD: "password"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}


def password_field_type(result: dict) -> str:
    fields = {str(key): field for key, field in result["data_schema"].schema.items()}
    return fields[CONF_PASSWORD].config["type"]


async def test_the_password_is_masked_when_signing_in(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    assert password_field_type(result) == TextSelectorType.PASSWORD


async def test_the_password_is_masked_when_signing_in_again(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)

    result = await config_entry.start_reauth_flow(hass)

    assert password_field_type(result) == TextSelectorType.PASSWORD


async def test_an_account_with_no_purifiers_is_logged_without_its_email(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cognito: MagicMock,
    mobile_api: FakeMobileApi,
    caplog: pytest.LogCaptureFixture,
) -> None:
    mobile_api.device_list = []

    await setup_integration(hass, config_entry)

    assert "no devices found" in caplog.text
    assert config_entry.data[CONF_USERNAME] not in caplog.text
