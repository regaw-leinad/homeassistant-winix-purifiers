"""Air quality used to show the gas sensor's number. That entity becomes the gas sensor."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .api import Attribute, ModelCapabilities
from .const import DOMAIN

OLD_KEY = "air_quality"
NEW_KEY = "gas_sensor"


@callback
def migrate_gas_sensor(hass: HomeAssistant, mac: str, capabilities: ModelCapabilities) -> None:
    registry = er.async_get(hass)
    old_unique_id = f"{DOMAIN}_{mac}_{OLD_KEY}"
    new_unique_id = f"{DOMAIN}_{mac}_{NEW_KEY}"

    old_entity_id = registry.async_get_entity_id("sensor", DOMAIN, old_unique_id)
    if old_entity_id and registry.async_get_entity_id("sensor", DOMAIN, new_unique_id):
        registry.async_remove(old_entity_id)
    elif old_entity_id:
        _rename(registry, old_entity_id, new_unique_id)

    gas_entity_id = registry.async_get_entity_id("sensor", DOMAIN, new_unique_id)
    has_no_gas_sensor = capabilities.available_attributes and not capabilities.reports(
        Attribute.AIR_QVALUE
    )
    if gas_entity_id and has_no_gas_sensor:
        registry.async_remove(gas_entity_id)


def _rename(registry: er.EntityRegistry, entity_id: str, new_unique_id: str) -> None:
    renamed = entity_id.removesuffix(OLD_KEY) + NEW_KEY
    if not entity_id.endswith(f"_{OLD_KEY}") or registry.async_get(renamed):
        registry.async_update_entity(entity_id, new_unique_id=new_unique_id)
        return
    registry.async_update_entity(entity_id, new_unique_id=new_unique_id, new_entity_id=renamed)
