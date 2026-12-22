"""Constants for the Winix Purifiers integration."""

from __future__ import annotations

import logging
from datetime import timedelta

from .api import Airflow

DOMAIN = "winix_purifiers"
LOGGER = logging.getLogger(__package__)

CONF_SCAN_INTERVAL = "scan_interval"
CONF_FILTER_REPLACEMENT_THRESHOLD = "filter_replacement_threshold"
CONF_LIVE_UPDATES = "live_updates"
CONF_CLIENT_INSTANCE_ID = "client_instance_id"

DEFAULT_LIVE_UPDATES = True

DEFAULT_SCAN_INTERVAL = 90  # seconds
# Winix blocks a device's status after about 10 requests in 10 minutes.
MIN_SCAN_INTERVAL = 90  # seconds

DEVICE_REFRESH_INTERVAL = timedelta(hours=1)

SEPARATE_ACCOUNT_GUIDE_URL = (
    "https://github.com/regaw-leinad/homeassistant-winix-purifiers"
    "/blob/main/docs/separate-winix-account.md"
)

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
# Shorter than the live source's refresh delay, so the reading asked for after a command
# is never held back.
COMMAND_SETTLE_SECONDS = 2.5

# Filter
DEFAULT_FILTER_REPLACEMENT_THRESHOLD = 10  # percent
