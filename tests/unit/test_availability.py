"""Polling and availability, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

import aiohttp
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.common import MockConfigEntry

from custom_components.winix_purifiers.api import UpstreamUnavailableError, WinixDeviceClient
from custom_components.winix_purifiers.api.device import Power

from .conftest import (
    C545_ATTRIBUTES,
    IDENTITY_ID,
    advance,
    entity_id,
    setup_integration,
    winix_device,
)
from .fake_winix import FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account")

OFFICE = "847207337F92_bc3q8lwuc0"
LIVING = "847207CA25BB_05z82up380"
POLL = 30

NO_DATA = {"headers": {"resultCode": "S100", "resultMessage": "no data"}, "body": {}}

TRANSIENT_FAILURES = [
    pytest.param(500, id="http-500"),
    pytest.param(502, id="http-502"),
    pytest.param(503, id="http-503"),
    pytest.param(504, id="http-504"),
    pytest.param(aiohttp.ClientConnectionError("EAI_AGAIN"), id="dns-or-connect"),
    pytest.param(TimeoutError(), id="timeout"),
    pytest.param({"message": "Internal server error"}, id="200-without-headers"),
    pytest.param("<html>502 Bad Gateway</html>", id="200-not-json"),
]


@pytest.fixture
def account_devices():
    return [
        winix_device(OFFICE, "Office", "847207337F92"),
        winix_device(LIVING, "Living Room", "847207CA25BB"),
    ]


@pytest.fixture(autouse=True)
def devices(fake_winix: FakeWinix) -> None:
    fake_winix.add_device(OFFICE, C545_ATTRIBUTES)
    fake_winix.add_device(LIVING, C545_ATTRIBUTES)


def office_fan(hass: HomeAssistant) -> str:
    return entity_id(hass, "fan", "winix_purifiers_847207337f92")


def living_fan(hass: HomeAssistant) -> str:
    return entity_id(hass, "fan", "winix_purifiers_847207ca25bb")


def logged(caplog: pytest.LogCaptureFixture, text: str) -> int:
    return sum(1 for r in caplog.records if text in r.getMessage())


async def test_connected_device_reports_device_state(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    await setup_integration(hass, config_entry)

    fan = hass.states.get(living_fan(hass))
    assert fan.state == STATE_ON
    assert fan.attributes["percentage"] == 50
    air_quality = entity_id(hass, "sensor", "winix_purifiers_847207ca25bb_air_quality")
    assert hass.states.get(air_quality).state == "108"


async def test_offline_device_is_unavailable_and_status_is_never_fetched(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_winix.devices[OFFICE].connected = False

    await setup_integration(hass, config_entry)
    status_at_setup = fake_winix.count(OFFICE, "status")
    for _ in range(5):
        await advance(hass, freezer, POLL)

    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert hass.states.get(living_fan(hass)).state == STATE_ON
    assert fake_winix.count(OFFICE, "connection") == 6
    assert fake_winix.count(OFFICE, "status") == status_at_setup
    assert logged(caplog, "Office is not connected to Winix") == 1


async def test_device_that_goes_offline_turns_unavailable_and_recovers(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, config_entry)
    assert hass.states.get(office_fan(hass)).state == STATE_ON

    fake_winix.devices[OFFICE].connected = False
    for _ in range(3):
        await advance(hass, freezer, POLL)
    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert logged(caplog, "Office is not connected to Winix") == 1

    fake_winix.devices[OFFICE].connected = True
    fake_winix.devices[OFFICE].attributes["A04"] = "03"
    await advance(hass, freezer, POLL)

    fan = hass.states.get(office_fan(hass))
    assert fan.state == STATE_ON
    assert fan.attributes["percentage"] == 75
    assert logged(caplog, "Office reconnected to Winix") == 1


@pytest.mark.parametrize(
    ("endpoint", "failure"),
    [pytest.param("connection", p.values[0], id=f"connection-{p.id}") for p in TRANSIENT_FAILURES]
    + [pytest.param("status", p.values[0], id=f"status-{p.id}") for p in TRANSIENT_FAILURES]
    # An empty connection body means not connected, so "no data" is only transient on status.
    + [pytest.param("status", NO_DATA, id="status-no-data")],
)
async def test_transient_winix_failure_keeps_last_known_state(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    endpoint: str,
    failure,
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail_until_healed(LIVING, endpoint, failure)
    fake_winix.devices[LIVING].attributes["A04"] = "03"

    # Past the 3-failure threshold that marks a device unreachable for real errors.
    for _ in range(5):
        await advance(hass, freezer, POLL)

    fan = hass.states.get(living_fan(hass))
    assert fan.state == STATE_ON
    assert fan.attributes["percentage"] == 50
    assert logged(caplog, "Error fetching winix_purifiers_Living Room data") == 1

    fake_winix.heal(LIVING)
    await advance(hass, freezer, POLL)

    assert hass.states.get(living_fan(hass)).attributes["percentage"] == 75
    assert logged(caplog, "Fetching winix_purifiers_Living Room data recovered") == 1


@pytest.mark.parametrize("status", [403, 429])
async def test_rate_limit_waits_a_minute_before_polling_again(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    status: int,
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail(LIVING, "status", status)

    await advance(hass, freezer, POLL)
    polls = fake_winix.count(LIVING, "connection")

    await advance(hass, freezer, POLL)
    assert fake_winix.count(LIVING, "connection") == polls
    assert hass.states.get(living_fan(hass)).state == STATE_ON

    await advance(hass, freezer, POLL)
    assert fake_winix.count(LIVING, "connection") == polls + 1


async def test_real_errors_mark_device_unavailable_after_three_polls(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, config_entry)
    fake_winix.fail_until_healed(
        LIVING,
        "status",
        {"headers": {"resultCode": "F100", "resultMessage": "parameter(s) not valid : device id"}},
    )

    for _ in range(2):
        await advance(hass, freezer, POLL)
    assert hass.states.get(living_fan(hass)).state == STATE_ON

    await advance(hass, freezer, POLL)
    assert hass.states.get(living_fan(hass)).state == STATE_UNAVAILABLE

    fake_winix.heal(LIVING)
    await advance(hass, freezer, POLL)
    assert hass.states.get(living_fan(hass)).state == STATE_ON


async def test_unknown_attribute_value_does_not_fail_the_poll(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    # Tower Prime reports airflow 08 (Super), which has no slot in our speed list.
    fake_winix.devices[LIVING].attributes["A04"] = "08"

    await setup_integration(hass, config_entry)

    assert hass.states.get(living_fan(hass)).state == STATE_ON
    air_quality = entity_id(hass, "sensor", "winix_purifiers_847207ca25bb_air_quality")
    assert hass.states.get(air_quality).state == "108"


async def test_device_failing_during_setup_does_not_block_the_others(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_winix.fail(OFFICE, "connection", 503)

    await setup_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(living_fan(hass)).state == STATE_ON
    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE

    await advance(hass, freezer, POLL)
    assert hass.states.get(office_fan(hass)).state == STATE_ON


async def test_control_response_without_result_is_an_error(
    hass: HomeAssistant, fake_winix: FakeWinix
) -> None:
    client = WinixDeviceClient(async_get_clientsession(hass), LIVING, IDENTITY_ID)
    malformed = {"statusCode": 200, "body": {}}
    fake_winix.fail(LIVING, "control", malformed, malformed)

    with pytest.raises(UpstreamUnavailableError):
        await client.set_power(Power.OFF)
