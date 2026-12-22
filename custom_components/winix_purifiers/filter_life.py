"""Filter life, worked out the way the Winix app does."""

from __future__ import annotations

from .api import WinixDevice

DEFAULT_FILTER_LIFE_MONTHS = 9
FILTER_HOURS_PER_MONTH = 30 * 24


def max_filter_hours(device: WinixDevice) -> int:
    """The model's filter period, or a shorter one set in the Winix app."""
    model_months = _months(device.model_filter_max_period) or DEFAULT_FILTER_LIFE_MONTHS
    user_months = _months(device.user_filter_max_period) or model_months
    return min(user_months, model_months) * FILTER_HOURS_PER_MONTH


def filter_life_percent(device: WinixDevice, hours_used: int) -> int:
    if hours_used <= 0:
        return 100
    max_hours = max_filter_hours(device)
    return round(max(max_hours - hours_used, 0) / max_hours * 100)


def _months(raw: str | None) -> int:
    try:
        return max(int(raw or 0), 0)
    except ValueError:
        return 0
