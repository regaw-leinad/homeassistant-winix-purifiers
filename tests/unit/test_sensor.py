"""Sensors, run in a real Home Assistant against a fake Winix API."""

from __future__ import annotations

import pytest
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.winix_purifiers.api import WinixModel
from custom_components.winix_purifiers.const import DOMAIN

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


def sensor_state(hass: HomeAssistant, key: str) -> str:
    return hass.states.get(entity_id(hass, "sensor", f"winix_purifiers_a1b2c3d4e5f6_{key}")).state


def has_sensor(hass: HomeAssistant, key: str) -> bool:
    unique_id = f"winix_purifiers_a1b2c3d4e5f6_{key}"
    return er.async_get(hass).async_get_entity_id("sensor", DOMAIN, unique_id) is not None


async def test_readings_only_some_models_report(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(
        DEVICE,
        {
            **C545_ATTRIBUTES,
            "S02": "7",
            "S04": "12",
            "S06": "45",
            "S15": "812",
            "S17": "640",
            "S18": "93",
        },
    )

    await setup_integration(hass, config_entry)

    assert sensor_state(hass, "pm1") == "7"
    assert sensor_state(hass, "pm25") == "12"
    assert sensor_state(hass, "pm10") == "45"
    assert sensor_state(hass, "fan_rpm") == "812"
    assert sensor_state(hass, "co2") == "640"
    assert sensor_state(hass, "purification_index") == "93"


async def test_a_purifier_that_reports_none_of_them_gets_no_extra_sensors(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, C545_ATTRIBUTES)

    await setup_integration(hass, config_entry)

    for key in ("pm1", "pm25", "pm10", "fan_rpm", "co2", "purification_index"):
        assert not has_sensor(hass, key)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("0", True, id="zero"),
        pytest.param("3", True, id="single digit"),
        pytest.param("119", True, id="measurement"),
        pytest.param("02", False, id="level code"),
        pytest.param("", False, id="empty"),
    ],
)
async def test_pm10_sensor_only_for_a_measurement(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    raw: str,
    expected: bool,
) -> None:
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "S05": "02", "S06": raw})

    await setup_integration(hass, config_entry)

    assert has_sensor(hass, "pm10") is expected


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        pytest.param({"A05": "01", "S08": "125"}, "good", id="good whatever the gas sensor reads"),
        pytest.param({"A05": "02"}, "fair", id="fair"),
        pytest.param({"A05": "03"}, "poor", id="poor"),
        pytest.param({"A05": "04"}, "poor", id="a fourth level without the catalog"),
        pytest.param({"A05": "01", "S07": "03"}, "good", id="AQI over the gas sensor's level"),
        pytest.param({"S07": "02"}, "fair", id="gas sensor level when there is no AQI"),
        pytest.param({"A05": "0.9"}, "good", id="decimal level: good"),
        pytest.param({"A05": "1.1"}, "fair", id="decimal level: fair"),
        pytest.param({"A05": "2.4"}, "poor", id="decimal level: poor"),
        pytest.param({"A05": "??"}, STATE_UNKNOWN, id="unreadable"),
    ],
)
async def test_air_quality_is_the_level_the_purifier_shows(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    attributes: dict[str, str],
    expected: str,
) -> None:
    base = {k: v for k, v in C545_ATTRIBUTES.items() if k not in ("A05", "S07", "S08")}
    fake_winix.add_device(DEVICE, {**base, **attributes})

    await setup_integration(hass, config_entry)

    assert sensor_state(hass, "air_quality_level") == expected


THREE_LEVELS = "01:Good/02:Fair/03:Poor"
FOUR_LEVELS = "01:Good/02:Fair/03:Poor/04:Very Poor"


@pytest.mark.parametrize(
    ("levels", "aqi", "expected"),
    [
        pytest.param(THREE_LEVELS, "02", "fair", id="three levels: second"),
        pytest.param(THREE_LEVELS, "03", "poor", id="three levels: worst"),
        pytest.param(THREE_LEVELS, "04", STATE_UNKNOWN, id="three levels: off the scale"),
        pytest.param(FOUR_LEVELS, "01", "good", id="four levels: best"),
        pytest.param(FOUR_LEVELS, "02", "average", id="four levels: second"),
        pytest.param(FOUR_LEVELS, "03", "fair", id="four levels: third"),
        pytest.param(FOUR_LEVELS, "04", "poor", id="four levels: worst"),
    ],
)
async def test_air_quality_is_named_like_the_winix_app_names_the_models_levels(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    catalog_models: list[WinixModel],
    levels: str,
    aqi: str,
    expected: str,
) -> None:
    catalog_models.append(WinixModel(model_id="C545", labels={"A05": levels}))
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "A05": aqi})

    await setup_integration(hass, config_entry)

    assert sensor_state(hass, "air_quality_level") == expected


async def test_the_gas_sensor_reading_is_its_own_sensor(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "S07": "01", "S08": "125"})

    await setup_integration(hass, config_entry)

    assert sensor_state(hass, "gas_sensor") == "125"


async def test_a_purifier_without_a_gas_sensor_has_no_gas_sensor(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    attributes = {k: v for k, v in C545_ATTRIBUTES.items() if k not in ("S07", "S08")}
    fake_winix.add_device(DEVICE, attributes)

    await setup_integration(hass, config_entry)

    assert sensor_state(hass, "air_quality_level") == "good"
    assert not has_sensor(hass, "gas_sensor")


def old_air_quality_sensor(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        "winix_purifiers_a1b2c3d4e5f6_air_quality",
        config_entry=config_entry,
        suggested_object_id="living_room_air_quality",
    )


async def test_the_old_air_quality_number_becomes_the_gas_sensor(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    old_air_quality_sensor(hass, config_entry)
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "S07": "01", "S08": "125"})

    await setup_integration(hass, config_entry)

    assert hass.states.get("sensor.living_room_gas_sensor").state == "125"
    assert hass.states.get("sensor.living_room_air_quality").state == "good"
    assert not has_sensor(hass, "air_quality")


async def test_the_old_air_quality_number_is_removed_without_a_gas_sensor(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    old_air_quality_sensor(hass, config_entry)
    attributes = {k: v for k, v in C545_ATTRIBUTES.items() if k not in ("S07", "S08")}
    fake_winix.add_device(DEVICE, attributes)

    await setup_integration(hass, config_entry)

    assert hass.states.get("sensor.living_room_air_quality").state == "good"
    assert not has_sensor(hass, "air_quality")
    assert not has_sensor(hass, "gas_sensor")


async def test_fan_speed_has_no_value_while_off(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_winix: FakeWinix
) -> None:
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "A02": "0"})

    await setup_integration(hass, config_entry)

    assert hass.states.get(fan_speed(hass)).state == STATE_UNKNOWN
