"""Constants for the Winix Purifiers integration."""

from __future__ import annotations

import logging

from .api import Airflow

DOMAIN = "winix_purifiers"
LOGGER = logging.getLogger(__package__)

CONF_SCAN_INTERVAL = "scan_interval"
CONF_FILTER_REPLACEMENT_THRESHOLD = "filter_replacement_threshold"

DEFAULT_SCAN_INTERVAL = 90  # seconds
# Winix blocks a device's status after about 10 requests in 10 minutes.
MIN_SCAN_INTERVAL = 90  # seconds

# Fan speed mapping (4 manual speeds, Sleep is a preset)
ORDERED_AIRFLOW_SPEEDS = [Airflow.LOW, Airflow.MEDIUM, Airflow.HIGH, Airflow.TURBO]

# Fan preset modes
PRESET_AUTO = "Auto"
PRESET_SLEEP = "Sleep"
PRESET_MODES = [PRESET_AUTO, PRESET_SLEEP]

# Reachability
UNREACHABLE_THRESHOLD = 3
# Used when Winix sends no Retry-After.
RATE_LIMIT_PAUSE_SECONDS = 600
# Winix keeps a device blocked a little past its Retry-After.
RATE_LIMIT_MARGIN_SECONDS = 30

# Command timing
COMMAND_DELAY_SECONDS = 1.5  # Delay between mode and airflow commands

# Filter
MAX_FILTER_HOURS = 6480
DEFAULT_FILTER_REPLACEMENT_THRESHOLD = 10  # percent
