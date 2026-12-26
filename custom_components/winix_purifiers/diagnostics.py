"""Diagnostics for Winix Purifiers."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.redact import async_redact_data

from .const import DOMAIN
from .coordinator import WinixDeviceCoordinator

REDACT_KEYS = {
    "username",
    "password",
    "refresh_token",
    "user_id",
    "access_token",
    "client_instance_id",
    "mac",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinators: dict[str, WinixDeviceCoordinator] = hass.data[DOMAIN][entry.entry_id]

    # A list, not keyed by device ID: redaction does not cover keys.
    devices_data = []
    for coordinator in coordinators.values():
        device_data = coordinator.data
        devices_data.append(
            {
                "model": device_data.info.model_name,
                "alias": device_data.info.device_alias,
                "mac": device_data.info.mac,
                "mcu_ver": device_data.info.mcu_ver,
                "model_filter_max_period": device_data.info.model_filter_max_period,
                "user_filter_max_period": device_data.info.user_filter_max_period,
                "reported_attributes": sorted(device_data.capabilities.available_attributes),
                "status": asdict(device_data.status),
                "reachable": device_data.reachable,
                "disconnect_reason": device_data.disconnect_reason,
                "has_received_data": device_data.has_received_data,
            }
        )

    updates = next((c.updates.current for c in coordinators.values()), None)
    return async_redact_data(
        {
            "config_entry": async_redact_data(dict(entry.data), REDACT_KEYS),
            "status_updates": updates,
            "devices": devices_data,
        },
        REDACT_KEYS,
    )
