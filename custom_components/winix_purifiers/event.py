"""Event entities for Winix purifiers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import WinixDeviceCoordinator
from .entity import WinixEntity

EVENT_PUT_BACK = "put_back"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Winix event entities."""
    coordinators: dict[str, WinixDeviceCoordinator] = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        WinixVirtualChildLockEvent(coordinator)
        for coordinator in coordinators.values()
        if coordinator.offers_virtual_child_lock
    )


class WinixVirtualChildLockEvent(WinixEntity, EventEntity):
    """Fires each time the virtual child lock puts settings back."""

    _attr_translation_key = "virtual_child_lock"
    _attr_event_types = [EVENT_PUT_BACK]

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"{DOMAIN}_{self.device_data.info.mac.lower()}_virtual_child_lock_activity"
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.on_put_back(self._put_back))

    @callback
    def _put_back(self, changes: Mapping[str, Any]) -> None:
        self._trigger_event(EVENT_PUT_BACK, {"settings": list(changes)})
        self.async_write_ha_state()
