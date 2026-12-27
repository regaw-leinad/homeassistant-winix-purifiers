"""Live updates, run in a real Home Assistant against a fake Winix API and live connection."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.winix_purifiers.const import CONF_CLIENT_INSTANCE_ID, DEFAULT_SCAN_INTERVAL
from custom_components.winix_purifiers.control_loop import ControlSettings
from custom_components.winix_purifiers.status import FailoverSettings, LiveSettings

from .conftest import C545_ATTRIBUTES, IDENTITY_ID, entity_id, setup_integration, winix_device
from .fake_live import FakeLive
from .fake_winix import Blocked, FakeWinix

pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account", "live")

OFFICE = "F6E5D4C3B2A1_officeroom"
LIVING = "A1B2C3D4E5F6_livingroom"

LIVE = LiveSettings()
GRACE = FailoverSettings().grace
POLL = DEFAULT_SCAN_INTERVAL


@pytest.fixture
def account_devices():
    return [
        winix_device(OFFICE, "Office", "F6E5D4C3B2A1"),
        winix_device(LIVING, "Living Room", "A1B2C3D4E5F6"),
    ]


@pytest.fixture(autouse=True)
def devices(fake_winix: FakeWinix) -> None:
    fake_winix.add_device(OFFICE, C545_ATTRIBUTES)
    fake_winix.add_device(LIVING, C545_ATTRIBUTES)


def office_fan(hass: HomeAssistant) -> str:
    return entity_id(hass, "fan", "winix_purifiers_f6e5d4c3b2a1")


def living_fan(hass: HomeAssistant) -> str:
    return entity_id(hass, "fan", "winix_purifiers_a1b2c3d4e5f6")


def logged(caplog: pytest.LogCaptureFixture, text: str) -> int:
    return sum(1 for r in caplog.records if text in r.getMessage())


def polls(fake_winix: FakeWinix) -> int:
    return sum(1 for _, endpoint in fake_winix.requests if endpoint in ("connection", "status"))


async def settle() -> None:
    for _ in range(50):
        await asyncio.sleep(0)


async def advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    """Advance time without waiting on tasks, since an unanswered request stays pending."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await settle()


async def setup_with_silent_office(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    entry.add_to_hass(hass)
    setup = asyncio.ensure_future(hass.config_entries.async_setup(entry.entry_id))
    await settle()
    await advance(hass, freezer, LIVE.reply_timeout)
    await setup
    await settle()


async def test_setup_reads_every_purifier_over_the_live_connection(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, live: FakeLive
) -> None:
    await setup_integration(hass, live_entry)

    assert live_entry.state is ConfigEntryState.LOADED
    assert live.open
    assert hass.states.get(office_fan(hass)).state == STATE_ON
    assert hass.states.get(living_fan(hass)).attributes["percentage"] == 50
    assert fake_winix.count(OFFICE, "request") == 1
    assert fake_winix.count(LIVING, "request") == 1
    assert polls(fake_winix) == 0


async def test_a_change_made_on_the_purifier_shows_right_away(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix, live: FakeLive
) -> None:
    await setup_integration(hass, live_entry)

    live.status(OFFICE, {**C545_ATTRIBUTES, "A02": "0"})
    await settle()

    assert hass.states.get(office_fan(hass)).state == STATE_OFF
    assert hass.states.get(living_fan(hass)).state == STATE_ON
    assert fake_winix.count(OFFICE, "request") == 1


async def test_a_sensor_only_message_updates_sensors_and_leaves_the_rest(
    hass: HomeAssistant, live_entry: MockConfigEntry, live: FakeLive
) -> None:
    await setup_integration(hass, live_entry)
    air_quality = entity_id(hass, "sensor", "winix_purifiers_f6e5d4c3b2a1_air_quality_level")
    gas_sensor = entity_id(hass, "sensor", "winix_purifiers_f6e5d4c3b2a1_gas_sensor")
    ambient_light = entity_id(hass, "sensor", "winix_purifiers_f6e5d4c3b2a1_ambient_light")

    live.sensors(OFFICE, {"S07": "02", "S08": "250", "S14": "26"})
    await settle()

    assert hass.states.get(air_quality).state == "fair"
    assert hass.states.get(gas_sensor).state == "250"
    assert hass.states.get(ambient_light).state == "26"
    fan = hass.states.get(office_fan(hass))
    assert fan.state == STATE_ON
    assert fan.attributes["percentage"] == 50


async def test_purifiers_are_asked_to_report_on_an_interval_without_polling(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)
    fake_winix.devices[OFFICE].attributes["S08"] = "300"

    for _ in range(3):
        await advance(hass, freezer, LIVE.report_interval)

    gas_sensor = entity_id(hass, "sensor", "winix_purifiers_f6e5d4c3b2a1_gas_sensor")
    assert hass.states.get(gas_sensor).state == "300"
    assert fake_winix.count(OFFICE, "request") == 4
    assert polls(fake_winix) == 0


async def test_a_purifier_winix_reports_offline_is_unavailable_until_it_returns(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    live: FakeLive,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)

    live.presence(OFFICE, connected=False)
    await settle()
    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert hass.states.get(living_fan(hass)).state == STATE_ON
    assert logged(caplog, "Office is not connected to Winix (MQTT_KEEP_ALIVE_TIMEOUT)") == 1

    live.presence(OFFICE, connected=True)
    live.status(OFFICE, {**C545_ATTRIBUTES, "A02": "0"})
    await settle()
    assert hass.states.get(office_fan(hass)).state == STATE_OFF
    assert logged(caplog, "Office reconnected to Winix") == 1


async def test_a_purifier_offline_at_startup_is_unavailable(
    hass: HomeAssistant, live_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.devices[OFFICE].connected = False

    await setup_integration(hass, live_entry)

    assert live_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert hass.states.get(living_fan(hass)).state == STATE_ON


async def test_a_purifier_that_stops_answering_turns_unavailable(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)
    fake_winix.devices[OFFICE].answers_live = False

    for _ in range(2):
        await advance(hass, freezer, LIVE.report_interval)
        await advance(hass, freezer, LIVE.reply_timeout)

    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert hass.states.get(living_fan(hass)).state == STATE_ON
    assert logged(caplog, "Office is not answering live update requests") == 1
    assert live.connects == 1
    assert polls(fake_winix) == 0

    fake_winix.devices[OFFICE].answers_live = True
    await advance(hass, freezer, LIVE.report_interval)
    assert hass.states.get(office_fan(hass)).state == STATE_ON


async def test_a_purifier_winix_refuses_to_ask_is_unavailable_until_it_answers(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)
    fake_winix.devices[OFFICE].connected = False

    await advance(hass, freezer, LIVE.report_interval)

    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert hass.states.get(living_fan(hass)).state == STATE_ON
    assert logged(caplog, "Office is not connected to Winix (offline)") == 1
    assert polls(fake_winix) == 0

    fake_winix.devices[OFFICE].connected = True
    await advance(hass, freezer, LIVE.report_interval)
    assert hass.states.get(office_fan(hass)).state == STATE_ON


# What Winix answered for a C545 after it was removed from the account.
async def test_a_purifier_winix_no_longer_has_registered_is_unavailable(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)
    not_registered = {
        "statusCode": 200,
        "headers": {"resultCode": "F100", "resultMessage": "device not registered"},
    }
    fake_winix.fail_until_healed(OFFICE, "request", not_registered)

    await advance(hass, freezer, LIVE.report_interval)

    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert hass.states.get(living_fan(hass)).state == STATE_ON
    assert polls(fake_winix) == 0


async def test_polling_takes_over_when_no_purifier_answers(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)
    for device in fake_winix.devices.values():
        device.answers_live = False

    for _ in range(2):
        await advance(hass, freezer, LIVE.report_interval)
        await advance(hass, freezer, LIVE.reply_timeout)
    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert not live.open

    await advance(hass, freezer, GRACE)

    assert polls(fake_winix) > 0
    assert hass.states.get(office_fan(hass)).state == STATE_ON
    assert hass.states.get(living_fan(hass)).state == STATE_ON


async def test_polling_runs_from_the_start_when_the_live_connection_fails(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
) -> None:
    live.connect_failures = [ConnectionError("refused")] * 2

    await setup_integration(hass, live_entry)

    assert hass.states.get(office_fan(hass)).state == STATE_ON
    assert fake_winix.count(OFFICE, "status") == 1
    assert fake_winix.count(OFFICE, "request") == 0

    await advance(hass, freezer, LIVE.reconnect_min)
    assert live.connects == 2
    await advance(hass, freezer, LIVE.reconnect_min * 2)
    assert live.open
    assert fake_winix.count(OFFICE, "request") == 1

    polls_when_live_returned = polls(fake_winix)
    fake_winix.devices[OFFICE].attributes["A02"] = "0"
    await advance(hass, freezer, POLL)
    assert polls(fake_winix) == polls_when_live_returned
    assert hass.states.get(office_fan(hass)).state == STATE_ON

    await advance(hass, freezer, LIVE.report_interval)
    assert hass.states.get(office_fan(hass)).state == STATE_OFF


async def test_a_short_drop_reconnects_without_polling(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)

    live.drop()
    fake_winix.devices[OFFICE].attributes["A02"] = "0"
    await advance(hass, freezer, LIVE.reconnect_min)

    assert live.open
    assert live.connects == 2
    assert hass.states.get(office_fan(hass)).state == STATE_OFF
    assert polls(fake_winix) == 0


async def test_polling_takes_over_when_the_connection_stays_down(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)
    live.connect_failures = [ConnectionError("refused")] * 100

    live.drop()
    await advance(hass, freezer, GRACE - 1)
    assert polls(fake_winix) == 0
    assert hass.states.get(office_fan(hass)).state == STATE_ON

    fake_winix.devices[OFFICE].attributes["A02"] = "0"
    await advance(hass, freezer, 1)
    assert hass.states.get(office_fan(hass)).state == STATE_OFF
    assert fake_winix.count(OFFICE, "status") == 1

    live.connect_failures = []
    await advance(hass, freezer, LIVE.reconnect_max)
    assert live.open
    polls_when_live_returned = polls(fake_winix)
    await advance(hass, freezer, POLL)
    assert polls(fake_winix) == polls_when_live_returned


async def test_a_command_shows_its_result_and_asks_for_a_reading_after(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_winix.devices[OFFICE].attributes.update({"A03": "01", "A04": "01"})
    await setup_integration(hass, live_entry)
    shown: list[int | None] = []
    hass.bus.async_listen(
        "state_changed",
        lambda event: shown.append(event.data["new_state"].attributes.get("percentage"))
        if event.data["entity_id"] == office_fan(hass)
        else None,
    )

    # Each write makes the purifier publish, the first one as manual at the old speed.
    await hass.services.async_call(
        "fan",
        "set_percentage",
        {ATTR_ENTITY_ID: office_fan(hass), "percentage": 75},
        blocking=True,
    )
    await settle()

    assert fake_winix.writes == [(OFFICE, "A03", "02"), (OFFICE, "A04", "03")]
    assert shown and set(shown) == {75}
    assert fake_winix.count(OFFICE, "request") == 1

    await advance(hass, freezer, LIVE.refresh_delay)
    assert fake_winix.count(OFFICE, "request") == 2
    assert polls(fake_winix) == 0


async def test_a_reading_that_still_shows_the_old_value_gets_the_command_sent_again(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    live: FakeLive,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "custom_components.winix_purifiers.coordinator.CONTROL_SETTINGS",
        ControlSettings(start_delay=0, report_timeout=0, check_timeout=60),
    )
    await setup_integration(hass, live_entry)
    office = fake_winix.devices[OFFICE]
    before = dict(office.attributes)
    office.answers_live = False
    power_off = (OFFICE, "A02", "0")

    turn_off = asyncio.ensure_future(
        hass.services.async_call(
            "fan", "turn_off", {ATTR_ENTITY_ID: office_fan(hass)}, blocking=True
        )
    )
    await settle()
    assert fake_winix.writes == [power_off]
    assert hass.states.get(office_fan(hass)).state == STATE_OFF

    live.status(OFFICE, before)
    await settle()
    assert fake_winix.writes == [power_off, power_off]
    assert hass.states.get(office_fan(hass)).state == STATE_OFF

    live.status(OFFICE, office.attributes)
    await turn_off
    assert fake_winix.writes == [power_off, power_off]

    # Once the command is done, the purifier's word is final again.
    live.status(OFFICE, before)
    await settle()
    assert hass.states.get(office_fan(hass)).state == STATE_ON


async def test_a_rate_limited_request_pauses_asking(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_integration(hass, live_entry)
    fake_winix.fail(OFFICE, "request", Blocked(retry_after=900))

    for _ in range(3):
        await advance(hass, freezer, LIVE.report_interval)
    assert fake_winix.count(OFFICE, "request") == 2
    assert fake_winix.count(LIVING, "request") == 4
    assert hass.states.get(office_fan(hass)).state == STATE_ON
    assert logged(caplog, "Office live status request was rate limited by Winix") == 1

    await advance(hass, freezer, LIVE.report_interval)
    assert fake_winix.count(OFFICE, "request") == 3


async def test_a_purifier_silent_at_startup_does_not_block_the_others(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_winix.devices[OFFICE].answers_live = False

    await setup_with_silent_office(hass, live_entry, freezer)

    assert live_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(office_fan(hass)).state == STATE_UNAVAILABLE
    assert hass.states.get(living_fan(hass)).state == STATE_ON


async def test_unloading_closes_the_live_connection(
    hass: HomeAssistant,
    live_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    live: FakeLive,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_integration(hass, live_entry)

    await hass.config_entries.async_unload(live_entry.entry_id)
    await advance(hass, freezer, LIVE.report_interval)

    assert not live.open
    assert live.connects == 1
    assert fake_winix.count(OFFICE, "request") == 1


async def test_turning_live_updates_off_polls_instead(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix, live: FakeLive
) -> None:
    await setup_integration(hass, config_entry)

    assert live.connects == 0
    assert fake_winix.count(OFFICE, "status") == 1
    assert hass.states.get(office_fan(hass)).state == STATE_ON


async def test_each_install_keeps_its_own_connection_id(
    hass: HomeAssistant, live_entry: MockConfigEntry, live: FakeLive
) -> None:
    await setup_integration(hass, live_entry)
    install_id = live_entry.data[CONF_CLIENT_INSTANCE_ID]

    await hass.config_entries.async_reload(live_entry.entry_id)
    await hass.async_block_till_done()

    assert len(install_id) == 32
    assert live_entry.data[CONF_CLIENT_INSTANCE_ID] == install_id
    assert live.client_ids == [f"{IDENTITY_ID}/os/android/ids/{install_id}"] * 2
