"""Switch entities for Winix purifiers."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Plasmawave, Power
from .const import DOMAIN, LOGGER
from .coordinator import WinixDeviceCoordinator
from .entity import WinixEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Winix switch entities."""
    coordinators: dict[str, WinixDeviceCoordinator] = hass.data[DOMAIN][entry.entry_id]
    entities: list[SwitchEntity] = []

    for coordinator in coordinators.values():
        caps = coordinator.data.capabilities

        if caps.has_plasmawave:
            entities.append(WinixPlasmawaveSwitch(coordinator))
        if caps.has_child_lock:
            entities.append(WinixChildLockSwitch(coordinator))
            entities.append(WinixPersistentChildLockSwitch(coordinator))
        # Only where the purifier has no child lock of its own: that one stops the press.
        if coordinator.offers_virtual_child_lock:
            entities.append(WinixVirtualChildLockSwitch(coordinator))
        if caps.has_child_lock or _is_disabled(hass, _virtual_child_lock_id(coordinator)):
            # Without its switch there would be no way to turn it off.
            coordinator.hold.turn_off()
        if not caps.has_child_lock or _is_disabled(hass, _persistent_child_lock_id(coordinator)):
            coordinator.persistent_lock.turn_off()
        if caps.has_pollution_lamp:
            entities.append(WinixPollutionLampSwitch(coordinator))
        if caps.has_uv:
            entities.append(WinixUVSwitch(coordinator))

    async_add_entities(entities)


def _virtual_child_lock_id(coordinator: WinixDeviceCoordinator) -> str:
    return f"{DOMAIN}_{coordinator.data.info.mac.lower()}_virtual_child_lock"


def _persistent_child_lock_id(coordinator: WinixDeviceCoordinator) -> str:
    return f"{DOMAIN}_{coordinator.data.info.mac.lower()}_persistent_child_lock"


def _is_disabled(hass: HomeAssistant, unique_id: str) -> bool:
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("switch", DOMAIN, unique_id)
    entry = registry.async_get(entity_id) if entity_id else None
    return entry is not None and entry.disabled


class WinixPlasmawaveSwitch(WinixEntity, SwitchEntity):
    """PlasmaWave ionizer toggle."""

    _attr_translation_key = "plasmawave"

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_plasmawave"

    @property
    def is_on(self) -> bool:
        return self.device_data.status.plasmawave == Plasmawave.ON

    async def async_turn_on(self, **kwargs) -> None:
        LOGGER.debug("switch:plasmawave:turn_on()")
        # Sent while off, a purifier reports PlasmaWave on and stays off.
        await self.coordinator.async_want({"power": Power.ON, "plasmawave": Plasmawave.ON})

    async def async_turn_off(self, **kwargs) -> None:
        LOGGER.debug("switch:plasmawave:turn_off()")
        await self.coordinator.async_want({"plasmawave": Plasmawave.OFF})


class WinixChildLockSwitch(WinixEntity, SwitchEntity):
    """Child lock toggle."""

    _attr_translation_key = "child_lock"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_child_lock"

    @property
    def is_on(self) -> bool:
        return self.device_data.status.child_lock == "1"

    async def async_turn_on(self, **kwargs) -> None:
        LOGGER.debug("switch:child_lock:turn_on()")
        await self.coordinator.async_want({"child_lock": "1"})

    async def async_turn_off(self, **kwargs) -> None:
        LOGGER.debug("switch:child_lock:turn_off()")
        await self.coordinator.async_want({"child_lock": "0"})


class WinixPersistentChildLockSwitch(WinixEntity, SwitchEntity):
    """Locks the purifier again when it drops its child lock by powering off."""

    _attr_translation_key = "persistent_child_lock"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = _persistent_child_lock_id(coordinator)

    @property
    def is_on(self) -> bool:
        return self.coordinator.persistent_lock.is_on()

    async def async_turn_on(self, **kwargs) -> None:
        LOGGER.debug("switch:persistent_child_lock:turn_on()")
        self.coordinator.persistent_lock.turn_on()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        LOGGER.debug("switch:persistent_child_lock:turn_off()")
        self.coordinator.persistent_lock.turn_off()
        self.async_write_ha_state()


class WinixVirtualChildLockSwitch(WinixEntity, SwitchEntity):
    """Puts back what the purifier's buttons change, for purifiers without a child lock."""

    _attr_translation_key = "virtual_child_lock"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = _virtual_child_lock_id(coordinator)

    @property
    def is_on(self) -> bool:
        return self.coordinator.hold.is_on()

    async def async_turn_on(self, **kwargs) -> None:
        LOGGER.debug("switch:virtual_child_lock:turn_on()")
        self.coordinator.hold.turn_on()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        LOGGER.debug("switch:virtual_child_lock:turn_off()")
        self.coordinator.hold.turn_off()
        self.async_write_ha_state()


class WinixPollutionLampSwitch(WinixEntity, SwitchEntity):
    """Pollution lamp (AQI indicator LED) toggle."""

    _attr_translation_key = "pollution_lamp"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_pollution_lamp"

    @property
    def is_on(self) -> bool:
        return self.device_data.status.pollution_lamp == "1"

    async def async_turn_on(self, **kwargs) -> None:
        LOGGER.debug("switch:pollution_lamp:turn_on()")
        await self.coordinator.async_want({"pollution_lamp": "1"})

    async def async_turn_off(self, **kwargs) -> None:
        LOGGER.debug("switch:pollution_lamp:turn_off()")
        await self.coordinator.async_want({"pollution_lamp": "0"})


class WinixUVSwitch(WinixEntity, SwitchEntity):
    """UV toggle."""

    _attr_translation_key = "uv"

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_uv"

    @property
    def is_on(self) -> bool:
        return self.device_data.status.uv == "1"

    async def async_turn_on(self, **kwargs) -> None:
        LOGGER.debug("switch:uv:turn_on()")
        await self.coordinator.async_want({"uv": "1"})

    async def async_turn_off(self, **kwargs) -> None:
        LOGGER.debug("switch:uv:turn_off()")
        await self.coordinator.async_want({"uv": "0"})
