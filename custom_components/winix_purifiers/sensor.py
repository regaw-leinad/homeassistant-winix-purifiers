"""Sensor entities for Winix purifiers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    LIGHT_LUX,
    PERCENTAGE,
    REVOLUTIONS_PER_MINUTE,
    EntityCategory,
    UnitOfDensity,
    UnitOfRatio,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .air_quality import LEVELS, air_quality_level
from .api import Airflow, Attribute, DeviceStatus, Mode, Power
from .const import DOMAIN
from .coordinator import WinixDeviceCoordinator
from .entity import WinixEntity
from .fan_speeds import fan_speeds
from .filter_life import filter_life_percent
from .update_mode import LIVE, POLLING


def _pm10(status: DeviceStatus) -> int | None:
    raw = status.pm10
    # Some models send their PM10 level here ("01" to "03"). Measurements aren't zero-padded.
    if raw is None or not raw.isdigit() or (len(raw) > 1 and raw.startswith("0")):
        return None
    return int(raw)


@dataclass(frozen=True)
class Measurement:
    """A reading only some models report."""

    attribute: Attribute
    value: Callable[[DeviceStatus], int | None]
    description: SensorEntityDescription


def _measurement(
    key: str,
    attribute: Attribute,
    value: Callable[[DeviceStatus], int | None],
    unit: str | None,
    device_class: SensorDeviceClass | None = None,
    entity_category: EntityCategory | None = None,
) -> Measurement:
    description = SensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=device_class,
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=entity_category,
    )
    return Measurement(attribute, value, description)


MEASUREMENTS = (
    _measurement(
        "pm1",
        Attribute.PM1,
        lambda status: status.pm1,
        UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        SensorDeviceClass.PM1,
    ),
    _measurement(
        "pm10",
        Attribute.PM10,
        _pm10,
        UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        SensorDeviceClass.PM10,
    ),
    _measurement(
        "co2",
        Attribute.CO2,
        lambda status: status.co2,
        UnitOfRatio.PARTS_PER_MILLION,
        SensorDeviceClass.CO2,
    ),
    _measurement(
        "purification_index",
        Attribute.PURIFICATION_INDEX,
        lambda status: status.purification_index,
        PERCENTAGE,
    ),
    _measurement(
        "gas_sensor",
        Attribute.AIR_QVALUE,
        lambda status: status.air_qvalue,
        None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    _measurement(
        "fan_rpm",
        Attribute.FAN_RPM,
        lambda status: status.fan_rpm,
        REVOLUTIONS_PER_MINUTE,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Winix sensor entities."""
    coordinators: dict[str, WinixDeviceCoordinator] = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = []

    for coordinator in coordinators.values():
        caps = coordinator.data.capabilities

        # Always available
        entities.append(WinixAirQualitySensor(coordinator))
        entities.append(WinixFilterLifeSensor(coordinator))
        entities.append(WinixFanSpeedSensor(coordinator))
        entities.append(WinixModeSensor(coordinator))
        entities.append(WinixConnectionSensor(coordinator))
        entities.append(WinixStatusUpdatesSensor(coordinator))

        # Model-dependent
        if caps.has_ambient_light:
            entities.append(WinixAmbientLightSensor(coordinator))
        if caps.has_pm25:
            entities.append(WinixPM25Sensor(coordinator))
        entities.extend(
            WinixMeasurementSensor(coordinator, measurement)
            for measurement in MEASUREMENTS
            if caps.reports(measurement.attribute)
            and measurement.value(coordinator.data.status) is not None
        )

    async_add_entities(entities)


class WinixAirQualitySensor(WinixEntity, SensorEntity):
    _attr_translation_key = "air_quality"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = LEVELS

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_air_quality_level"

    @property
    def native_value(self) -> str | None:
        data = self.device_data
        aqi_values = data.catalog.values(data.info.model_id, Attribute.AQI)
        return air_quality_level(data.status, aqi_values)


class WinixPM25Sensor(WinixEntity, SensorEntity):
    """PM2.5 particulate sensor (Tower XQ, T800)."""

    _attr_translation_key = "pm25"
    _attr_device_class = SensorDeviceClass.PM25
    _attr_native_unit_of_measurement = "µg/m³"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_pm25"

    @property
    def native_value(self) -> int | None:
        return self.device_data.status.pm25


class WinixMeasurementSensor(WinixEntity, SensorEntity):
    def __init__(self, coordinator: WinixDeviceCoordinator, measurement: Measurement) -> None:
        super().__init__(coordinator)
        self.entity_description = measurement.description
        self._value = measurement.value
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_{measurement.description.key}"

    @property
    def native_value(self) -> int | None:
        return self._value(self.device_data.status)


class WinixAmbientLightSensor(WinixEntity, SensorEntity):
    """Ambient light sensor."""

    _attr_translation_key = "ambient_light"
    _attr_device_class = SensorDeviceClass.ILLUMINANCE
    _attr_native_unit_of_measurement = LIGHT_LUX
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_ambient_light"

    @property
    def native_value(self) -> int | None:
        return self.device_data.status.ambient_light


class WinixFilterLifeSensor(WinixEntity, SensorEntity):
    """Filter life remaining percentage."""

    _attr_translation_key = "filter_life"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_filter_life"

    @property
    def native_value(self) -> int:
        data = self.device_data
        return filter_life_percent(data.info, data.status.filter_hours)


class WinixFanSpeedSensor(WinixEntity, SensorEntity):
    """Fan speed as a percentage, for graphing how hard the purifier works."""

    _attr_translation_key = "fan_speed"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_fan_speed"

    @property
    def native_value(self) -> int | None:
        status = self.device_data.status
        if status.power != Power.ON:
            return None
        data = self.device_data
        speeds = fan_speeds(data.catalog.values(data.info.model_id, Attribute.AIRFLOW))
        if status.airflow == Airflow.SLEEP:
            # Sleep runs below the lowest speed, so show it at half of that.
            return speeds.percentage(speeds.speeds[0]) // 2
        return speeds.percentage(status.airflow)


class WinixModeSensor(WinixEntity, SensorEntity):
    """The running mode, so mode changes show in history."""

    _attr_translation_key = "mode"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["auto", "manual", "sleep"]
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_mode"

    @property
    def native_value(self) -> str | None:
        status = self.device_data.status
        if status.power != Power.ON:
            return None
        if status.mode == Mode.AUTO:
            return "auto"
        if status.airflow == Airflow.SLEEP:
            return "sleep"
        return "manual"


# Winix's reason when the purifier closed its own connection, as its Wi-Fi button does.
_CLOSED_BY_PURIFIER = "CLIENT_INITIATED_DISCONNECT"


class WinixConnectionSensor(WinixEntity, SensorEntity):
    """Whether the purifier is connected and, if not, whether its Wi-Fi was turned off."""

    _attr_translation_key = "connection"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["connected", "wifi_off", "lost"]
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_connection"

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str | None:
        data = self.device_data
        if data.reachable is None:
            return None
        if data.reachable:
            return "connected"
        return "wifi_off" if data.disconnect_reason == _CLOSED_BY_PURIFIER else "lost"


class WinixStatusUpdatesSensor(WinixEntity, SensorEntity):
    """Whether status is arriving live or by polling."""

    _attr_translation_key = "status_updates"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [LIVE, POLLING]
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: WinixDeviceCoordinator) -> None:
        super().__init__(coordinator)
        mac = self.device_data.info.mac.lower()
        self._attr_unique_id = f"{DOMAIN}_{mac}_status_updates"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.updates.listen(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str | None:
        return self.coordinator.updates.current
