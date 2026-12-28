"""Air quality naming for every model in Winix's catalog."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.winix_purifiers.air_quality import (
    AVERAGE,
    FAIR,
    GOOD,
    POOR,
    air_quality_level,
)
from custom_components.winix_purifiers.api import AirQuality, DeviceStatus, WinixDeviceClient

CATALOG = json.loads((Path(__file__).parent.parent / "fixtures" / "winix-catalog.json").read_text())
PURIFIERS = {
    model_id: model["attributes"]["A05"]
    for model_id, model in CATALOG.items()
    if "A05" in model["attributes"]
}


def status(**attributes: str) -> DeviceStatus:
    return WinixDeviceClient.parse_status(attributes)


def values(labels: str) -> list[str]:
    return [label.split(":")[0] for label in labels.split("/")]


@pytest.mark.parametrize("labels", PURIFIERS.values(), ids=PURIFIERS.keys())
def test_every_model_reads_good_at_its_best_and_poor_at_its_worst(labels: str) -> None:
    levels = values(labels)

    assert air_quality_level(status(A05=levels[0]), levels) == GOOD
    assert air_quality_level(status(A05=levels[-1]), levels) == POOR


@pytest.mark.parametrize("labels", PURIFIERS.values(), ids=PURIFIERS.keys())
def test_every_level_a_model_lists_has_a_name(labels: str) -> None:
    levels = values(labels)
    expected = [GOOD, FAIR, POOR] if len(levels) == 3 else [GOOD, AVERAGE, FAIR, POOR]

    assert [air_quality_level(status(A05=level), levels) for level in levels] == expected


def test_the_gas_sensor_level_is_used_only_without_an_aqi() -> None:
    assert air_quality_level(status(A05="01", S07="03"), ["01", "02", "03"]) == GOOD
    assert air_quality_level(status(S07="03"), ["01", "02", "03"]) == POOR


def test_it_is_unknown_when_the_purifier_reports_neither() -> None:
    assert air_quality_level(status(A02="1"), None) is None


def test_every_winix_level_code_is_one_the_status_can_hold() -> None:
    codes = {code for labels in PURIFIERS.values() for code in values(labels)}

    assert codes <= {level.value for level in AirQuality}
