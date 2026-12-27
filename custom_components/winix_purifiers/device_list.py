"""Keeps the purifier list current after startup."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .api import WinixDevice
from .const import DOMAIN, LOGGER
from .coordinator import WinixDeviceCoordinator

NOT_PURIFIER_GROUPS = ("deh", "acn")


def is_purifier(device: WinixDevice) -> bool:
    return not device.product_group.lower().startswith(NOT_PURIFIER_GROUPS)


def only_purifiers(devices: list[WinixDevice]) -> list[WinixDevice]:
    return [device for device in devices if is_purifier(device)]


class DeviceSource(Protocol):
    async def get_devices(self) -> list[WinixDevice]: ...


class DeviceListRefresher:
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        source: DeviceSource,
        coordinators: Mapping[str, WinixDeviceCoordinator],
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._source = source
        self._coordinators = coordinators

    async def refresh(self, _now: datetime | None = None) -> None:
        try:
            devices = only_purifiers(await self._source.get_devices())
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Could not refresh the purifier list (%s: %s)", type(err).__name__, err)
            return

        if {device.device_id for device in devices} != set(self._coordinators):
            LOGGER.info("The purifiers on the Winix account changed, reloading")
            self._hass.config_entries.async_schedule_reload(self._entry.entry_id)
            return

        for device in devices:
            if self._coordinators[device.device_id].update_info(device):
                self._update_registry(device)

    def _update_registry(self, device: WinixDevice) -> None:
        registry = dr.async_get(self._hass)
        identifier = (DOMAIN, device.mac.lower())
        for known in dr.async_entries_for_config_entry(registry, self._entry.entry_id):
            if identifier not in known.identifiers:
                continue
            registry.async_update_device(
                known.id,
                name=device.device_alias,
                model=device.model_name,
                sw_version=device.mcu_ver,
            )
