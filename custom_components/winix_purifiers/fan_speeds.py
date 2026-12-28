"""The fan speeds a purifier model has, from the airflow values Winix lists for it."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.util.percentage import (
    ordered_list_item_to_percentage,
    percentage_to_ordered_list_item,
)

from .api import Airflow

_SLOWEST_FIRST = (Airflow.LOW, Airflow.MEDIUM, Airflow.HIGH, Airflow.TURBO, Airflow.SUPER)


@dataclass(frozen=True)
class FanSpeeds:
    speeds: tuple[Airflow, ...]
    has_sleep: bool

    def percentage(self, airflow: Airflow) -> int:
        return ordered_list_item_to_percentage(list(self.speeds), self._nearest(airflow))

    def airflow(self, percentage: int) -> Airflow:
        return percentage_to_ordered_list_item(list(self.speeds), percentage)

    def _nearest(self, airflow: Airflow) -> Airflow:
        if airflow not in _SLOWEST_FIRST:
            return self.speeds[0]
        rank = _SLOWEST_FIRST.index(airflow)
        not_faster = [speed for speed in self.speeds if _SLOWEST_FIRST.index(speed) <= rank]
        return not_faster[-1] if not_faster else self.speeds[0]


WITHOUT_CATALOG = FanSpeeds((Airflow.LOW, Airflow.MEDIUM, Airflow.HIGH, Airflow.TURBO), True)


def fan_speeds(airflow_values: list[str] | None) -> FanSpeeds:
    speeds = tuple(speed for speed in _SLOWEST_FIRST if speed in (airflow_values or ()))
    if not speeds:
        return WITHOUT_CATALOG
    return FanSpeeds(speeds, Airflow.SLEEP in (airflow_values or ()))
