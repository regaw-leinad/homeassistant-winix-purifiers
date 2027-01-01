"""Constants for the Winix Purifiers integration."""

from __future__ import annotations

import logging
from datetime import timedelta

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
# The least time between refreshes asked for by something seen on the live connection.
DEVICE_REFRESH_COOLDOWN = timedelta(minutes=5)

SEPARATE_ACCOUNT_GUIDE_URL = (
    "https://github.com/regaw-leinad/homeassistant-winix-purifiers"
    "/blob/main/docs/separate-winix-account.md"
)

# Fan preset modes
PRESET_AUTO = "Auto"
PRESET_SLEEP = "Sleep"

# Reachability
UNREACHABLE_THRESHOLD = 3
# Used when Winix sends no Retry-After.
RATE_LIMIT_PAUSE_SECONDS = 600
# Winix keeps a device blocked a little past its Retry-After.
RATE_LIMIT_MARGIN_SECONDS = 30

# Filter
DEFAULT_FILTER_REPLACEMENT_THRESHOLD = 10  # percent
