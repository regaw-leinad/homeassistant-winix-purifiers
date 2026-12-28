"""The purifier's air quality level, named the way the Winix app names it."""

from __future__ import annotations

from .api import AirQuality, DeviceStatus

GOOD = "good"
AVERAGE = "average"
FAIR = "fair"
POOR = "poor"

LEVELS = [GOOD, AVERAGE, FAIR, POOR]

_SCALE_BY_LEVEL_COUNT = {
    3: (GOOD, FAIR, POOR),
    4: (GOOD, AVERAGE, FAIR, POOR),
}
_SCALE_WITHOUT_CATALOG = (GOOD, FAIR, POOR, POOR)


def air_quality_level(status: DeviceStatus, aqi_values: list[str] | None) -> str | None:
    """From the AQI (A05) the purifier's light shows, else from its gas sensor (S07).

    aqi_values are the model's AQI values from Winix's catalog, best first.
    """
    if status.aqi is None:
        return _by_position(status.air_quality)

    scale = _SCALE_BY_LEVEL_COUNT.get(len(aqi_values)) if aqi_values else None
    if not aqi_values or not scale:
        return _by_position(status.aqi)
    if status.aqi not in aqi_values:
        return None
    return scale[aqi_values.index(status.aqi)]


def _by_position(level: AirQuality | None) -> str | None:
    if level is None:
        return None
    return _SCALE_WITHOUT_CATALOG[list(AirQuality).index(level)]
