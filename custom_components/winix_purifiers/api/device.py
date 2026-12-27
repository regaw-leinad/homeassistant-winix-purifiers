"""Winix device models, enums, and types."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Attribute(StrEnum):
    """Device status/control attribute codes."""

    POWER = "A02"
    MODE = "A03"
    AIRFLOW = "A04"
    AQI = "A05"
    PLASMAWAVE = "A07"
    CHILD_LOCK = "A08"
    POLLUTION_LAMP = "A09"
    UV = "A10"
    FILTER_DOOR = "A11"
    FILTER_DETECT = "A12"
    TIMER = "A15"
    BRIGHTNESS = "A16"
    FILTER_HOURS = "A21"
    PM1 = "S02"
    PM25 = "S04"
    PM10 = "S06"
    AIR_QUALITY = "S07"
    AIR_QVALUE = "S08"
    AMBIENT_LIGHT = "S14"
    FAN_RPM = "S15"
    CO2 = "S17"
    PURIFICATION_INDEX = "S18"


class Power(StrEnum):
    OFF = "0"
    ON = "1"


class Mode(StrEnum):
    AUTO = "01"
    MANUAL = "02"


class Airflow(StrEnum):
    LOW = "01"
    MEDIUM = "02"
    HIGH = "03"
    TURBO = "05"
    SLEEP = "06"
    SUPER = "08"


class AirQuality(StrEnum):
    GOOD = "01"
    FAIR = "02"
    POOR = "03"
    VERY_POOR = "04"  # Tower XQ has 4 levels


class Plasmawave(StrEnum):
    OFF = "0"
    ON = "1"


@dataclass
class DeviceStatus:
    """Parsed device status from the IoT API."""

    power: Power
    mode: Mode
    airflow: Airflow
    plasmawave: Plasmawave
    filter_hours: int
    # A05, the overall level the purifier's light shows.
    aqi: AirQuality | None = None
    # S07, the gas sensor's level.
    air_quality: AirQuality | None = None
    air_qvalue: int | None = None
    # Model-dependent fields
    ambient_light: int | None = None
    pm1: int | None = None
    pm25: int | None = None
    # As sent: a µg/m³ number on some models, a level code like "02" on others.
    pm10: str | None = None
    co2: int | None = None
    fan_rpm: int | None = None
    purification_index: int | None = None
    timer: int | None = None
    child_lock: str | None = None
    brightness: str | None = None
    pollution_lamp: str | None = None
    uv: str | None = None
    filter_door: str | None = None
    filter_detect: str | None = None


@dataclass
class WinixDevice:
    """Device metadata from getDeviceInfoList API."""

    device_id: str
    mac: str
    device_alias: str
    model_name: str
    model_id: str = ""
    product_group: str = ""
    mcu_ver: str = ""
    wifi_ver: str = ""
    device_loc_code: str = ""
    filter_replace_date: str = ""
    filter_alarm_month: str | None = None
    # Months
    model_filter_max_period: str | None = None
    user_filter_max_period: str | None = None


@dataclass
class WinixModel:
    """A model from Winix's catalog (getAllModelGroupInfoList)."""

    model_id: str
    # Value labels per attribute code, as "value:label/value:label".
    labels: dict[str, str] = field(default_factory=dict)


@dataclass
class ModelCapabilities:
    """Feature detection based on model name and available attributes."""

    model_name: str
    available_attributes: set[str] = field(default_factory=set)

    def reports(self, attribute: Attribute) -> bool:
        return attribute in self.available_attributes

    @property
    def has_plasmawave(self) -> bool:
        return Attribute.PLASMAWAVE in self.available_attributes

    @property
    def has_brightness(self) -> bool:
        return Attribute.BRIGHTNESS in self.available_attributes

    @property
    def has_child_lock(self) -> bool:
        return Attribute.CHILD_LOCK in self.available_attributes

    @property
    def has_ambient_light(self) -> bool:
        return Attribute.AMBIENT_LIGHT in self.available_attributes

    @property
    def has_pm25(self) -> bool:
        return Attribute.PM25 in self.available_attributes

    @property
    def has_timer(self) -> bool:
        return Attribute.TIMER in self.available_attributes

    @property
    def has_pollution_lamp(self) -> bool:
        return Attribute.POLLUTION_LAMP in self.available_attributes

    @property
    def has_uv(self) -> bool:
        return Attribute.UV in self.available_attributes

    @property
    def has_filter_door(self) -> bool:
        return Attribute.FILTER_DOOR in self.available_attributes

    @property
    def has_filter_detect(self) -> bool:
        return Attribute.FILTER_DETECT in self.available_attributes
