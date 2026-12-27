"""Fan speeds and presets, for every model in Winix's catalog and in a real Home Assistant."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.components.fan import NotValidPresetModeError
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.winix_purifiers.api import Airflow, WinixModel
from custom_components.winix_purifiers.fan_speeds import WITHOUT_CATALOG, fan_speeds

from .conftest import C545_ATTRIBUTES, entity_id, setup_integration, winix_device
from .fake_winix import FakeWinix

CATALOG = json.loads((Path(__file__).parent.parent / "fixtures" / "winix-catalog.json").read_text())
PURIFIERS = {
    model_id: model["attributes"]["A04"]
    for model_id, model in CATALOG.items()
    if "A05" in model["attributes"]
}
DEVICE = "A1B2C3D4E5F6_livingroom"
LOW, MEDIUM, HIGH, TURBO, SLEEP, SUPER = (
    Airflow.LOW,
    Airflow.MEDIUM,
    Airflow.HIGH,
    Airflow.TURBO,
    Airflow.SLEEP,
    Airflow.SUPER,
)


def values(labels: str) -> list[str]:
    return [label.split(":")[0] for label in labels.split("/")]


@pytest.mark.parametrize("labels", PURIFIERS.values(), ids=PURIFIERS.keys())
def test_every_model_offers_exactly_the_speeds_winix_lists_for_it(labels: str) -> None:
    listed = values(labels)

    speeds = fan_speeds(listed)

    assert sorted([*speeds.speeds, *([SLEEP] if speeds.has_sleep else [])]) == sorted(listed)


@pytest.mark.parametrize("labels", PURIFIERS.values(), ids=PURIFIERS.keys())
def test_every_speed_a_model_has_survives_a_round_trip_through_the_slider(labels: str) -> None:
    speeds = fan_speeds(values(labels))

    assert [speeds.airflow(speeds.percentage(speed)) for speed in speeds.speeds] == list(
        speeds.speeds
    )
    assert speeds.percentage(speeds.speeds[-1]) == 100


@pytest.mark.parametrize(
    ("model", "expected", "has_sleep"),
    [
        pytest.param("C545", (LOW, MEDIUM, HIGH, TURBO), True, id="four speeds"),
        pytest.param("T500_US", (LOW, MEDIUM, HIGH), True, id="no turbo"),
        pytest.param("T1000_AU", (LOW, MEDIUM, HIGH, TURBO, SUPER), True, id="super"),
        pytest.param("T1000_PPS", (LOW, MEDIUM, HIGH, TURBO), False, id="no sleep"),
    ],
)
def test_speeds_by_model(model: str, expected: tuple[Airflow, ...], has_sleep: bool) -> None:
    speeds = fan_speeds(values(PURIFIERS[model]))

    assert speeds.speeds == expected
    assert speeds.has_sleep is has_sleep


@pytest.mark.parametrize("listed", [None, [], ["06"], ["99"]])
def test_without_usable_catalog_values_it_is_four_speeds_and_sleep(
    listed: list[str] | None,
) -> None:
    assert fan_speeds(listed) == WITHOUT_CATALOG
    assert WITHOUT_CATALOG.speeds == (LOW, MEDIUM, HIGH, TURBO)
    assert WITHOUT_CATALOG.has_sleep


def test_a_speed_the_model_does_not_list_shows_as_the_nearest_one_below() -> None:
    three = fan_speeds(["01", "02", "03", "06"])

    assert three.percentage(TURBO) == 100
    assert three.percentage(SUPER) == 100
    assert WITHOUT_CATALOG.percentage(SUPER) == 100
    assert three.percentage(SLEEP) == 33


pytestmark = pytest.mark.usefixtures("enable_custom_integrations", "mock_account")


@pytest.fixture
def account_devices():
    return [winix_device(DEVICE, "Living Room", "A1B2C3D4E5F6")]


def fan(hass: HomeAssistant) -> str:
    return entity_id(hass, "fan", "winix_purifiers_a1b2c3d4e5f6")


async def set_up(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    fake_winix: FakeWinix,
    catalog_models: list[WinixModel],
    airflow_labels: str | None,
    **attributes: str,
) -> None:
    if airflow_labels:
        catalog_models.append(WinixModel(model_id="C545", labels={"A04": airflow_labels}))
    fake_winix.add_device(DEVICE, {**C545_ATTRIBUTES, "A03": "02", **attributes})
    await setup_integration(hass, entry)


async def set_percentage(hass: HomeAssistant, percentage: int) -> None:
    await hass.services.async_call(
        "fan",
        "set_percentage",
        {ATTR_ENTITY_ID: fan(hass), "percentage": percentage},
        blocking=True,
    )


@pytest.mark.parametrize(
    ("model", "airflow", "percentage", "step", "presets"),
    [
        pytest.param("C545", "05", 100, 25, ["Auto", "Sleep"], id="four speeds"),
        pytest.param("T500_US", "03", 100, 100 / 3, ["Auto", "Sleep"], id="no turbo"),
        pytest.param("T1000_AU", "05", 80, 20, ["Auto", "Sleep"], id="super"),
        pytest.param("T1000_AU", "08", 100, 20, ["Auto", "Sleep"], id="at super"),
        pytest.param("T1000_PPS", "05", 100, 25, ["Auto"], id="no sleep"),
    ],
)
async def test_the_fan_offers_what_the_model_has(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    catalog_models: list[WinixModel],
    model: str,
    airflow: str,
    percentage: int,
    step: float,
    presets: list[str],
) -> None:
    await set_up(hass, config_entry, fake_winix, catalog_models, PURIFIERS[model], A04=airflow)

    state = hass.states.get(fan(hass))
    assert state.attributes["percentage"] == percentage
    assert state.attributes["percentage_step"] == pytest.approx(step)
    assert state.attributes["preset_modes"] == presets


@pytest.mark.parametrize(
    ("model", "percentage", "sent"),
    [
        pytest.param("C545", 100, "05", id="four speeds"),
        pytest.param("T500_US", 100, "03", id="no turbo"),
        pytest.param("T500_US", 66, "02", id="no turbo, middle"),
        pytest.param("T1000_AU", 100, "08", id="super"),
        pytest.param("T1000_AU", 80, "05", id="turbo below super"),
    ],
)
async def test_the_slider_sends_only_speeds_the_model_has(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    catalog_models: list[WinixModel],
    model: str,
    percentage: int,
    sent: str,
) -> None:
    await set_up(hass, config_entry, fake_winix, catalog_models, PURIFIERS[model], A04="01")

    await set_percentage(hass, percentage)

    assert fake_winix.devices[DEVICE].attributes["A04"] == sent
    assert hass.states.get(fan(hass)).attributes["percentage"] == percentage


async def test_without_the_catalog_the_fan_has_four_speeds_and_sleep(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    catalog_models: list[WinixModel],
) -> None:
    await set_up(hass, config_entry, fake_winix, catalog_models, None, A04="08")

    state = hass.states.get(fan(hass))
    assert state.attributes["percentage"] == 100
    assert state.attributes["percentage_step"] == 25
    assert state.attributes["preset_modes"] == ["Auto", "Sleep"]

    await set_percentage(hass, 100)
    assert fake_winix.devices[DEVICE].attributes["A04"] == "05"


async def test_sleep_is_refused_on_a_model_without_it(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    fake_winix: FakeWinix,
    catalog_models: list[WinixModel],
) -> None:
    await set_up(hass, config_entry, fake_winix, catalog_models, PURIFIERS["T1000_PPS"], A04="01")

    with pytest.raises(NotValidPresetModeError):
        await hass.services.async_call(
            "fan",
            "set_preset_mode",
            {ATTR_ENTITY_ID: fan(hass), "preset_mode": "Sleep"},
            blocking=True,
        )

    assert fake_winix.devices[DEVICE].attributes["A04"] == "01"
