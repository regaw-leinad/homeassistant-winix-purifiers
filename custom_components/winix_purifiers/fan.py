"""Fan entity for Winix air purifiers."""

from __future__ import annotations

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Airflow, Attribute, Mode, Power
from .const import DOMAIN, LOGGER, PRESET_AUTO, PRESET_SLEEP
from .coordinator import WinixDeviceCoordinator
from .entity import WinixEntity
from .fan_speeds import FanSpeeds, fan_speeds


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Winix fan entities."""
    coordinators: dict[str, WinixDeviceCoordinator] = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(WinixFan(coordinator) for coordinator in coordinators.values())


class WinixFan(WinixEntity, FanEntity):
    """Represents a Winix air purifier as a fan entity."""

    _attr_supported_features = (
        FanEntityFeature.SET_SPEED
        | FanEntityFeature.PRESET_MODE
        | FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
    )

    def __init__(
        self,
        coordinator: WinixDeviceCoordinator,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{DOMAIN}_{self.device_data.info.mac.lower()}"

    @property
    def name(self) -> str | None:
        # Primary entity uses the device name
        return None

    @property
    def _speeds(self) -> FanSpeeds:
        data = self.device_data
        return fan_speeds(data.catalog.values(data.info.model_id, Attribute.AIRFLOW))

    @property
    def speed_count(self) -> int:
        return len(self._speeds.speeds)

    @property
    def preset_modes(self) -> list[str]:
        return [PRESET_AUTO, PRESET_SLEEP] if self._speeds.has_sleep else [PRESET_AUTO]

    @property
    def is_on(self) -> bool:
        return self.device_data.status.power == Power.ON

    @property
    def percentage(self) -> int | None:
        status = self.device_data.status

        if status.power == Power.OFF:
            return 0

        # In Sleep preset, hide the slider
        if status.mode == Mode.MANUAL and status.airflow == Airflow.SLEEP:
            return None

        # In Auto mode, the device may pick sleep-level airflow when
        # air quality is good - show it as the lowest visible speed
        return self._speeds.percentage(status.airflow)

    @property
    def preset_mode(self) -> str | None:
        status = self.device_data.status

        if status.power == Power.OFF:
            return None
        if status.mode == Mode.AUTO:
            return PRESET_AUTO
        if status.airflow == Airflow.SLEEP:
            return PRESET_SLEEP

        return None

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs,
    ) -> None:
        """Turn on the purifier, optionally setting speed or preset."""
        LOGGER.debug("fan:async_turn_on(pct=%s, preset=%s)", percentage, preset_mode)

        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
            return

        if percentage is not None:
            await self.async_set_percentage(percentage)
            return

        await self.coordinator.async_want({"power": Power.ON})

    async def async_turn_off(self, **kwargs) -> None:
        """Turn off the purifier."""
        LOGGER.debug("fan:async_turn_off()")
        await self.coordinator.async_want(
            {"power": Power.OFF}, drop=("mode", "airflow", "plasmawave")
        )

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the fan speed percentage."""
        LOGGER.debug("fan:async_set_percentage(%d)", percentage)

        if percentage == 0:
            await self.async_turn_off()
            return

        await self._set_airflow(self._speeds.airflow(percentage))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set a preset mode (Auto or Sleep)."""
        LOGGER.debug("fan:async_set_preset_mode(%s)", preset_mode)
        if preset_mode == PRESET_AUTO:
            await self.coordinator.async_want(
                {"power": Power.ON, "mode": Mode.AUTO}, drop=("airflow",)
            )
            return
        await self._set_airflow(Airflow.SLEEP)

    async def _set_airflow(self, airflow: Airflow) -> None:
        # A purifier only takes a speed in manual mode.
        await self.coordinator.async_want(
            {"power": Power.ON, "mode": Mode.MANUAL, "airflow": airflow}
        )
