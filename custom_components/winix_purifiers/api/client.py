"""Winix device control and status API client."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable, Mapping
from enum import StrEnum
from typing import Any

import aiohttp

from .const import (
    CONTROL_RETRY_DELAY_SECONDS,
    URL_DEVICE_CONNECTION,
    URL_DEVICE_CONTROL,
    URL_DEVICE_REQUEST_STATUS,
    URL_DEVICE_STATUS,
)
from .device import (
    Airflow,
    AirQuality,
    Attribute,
    DeviceStatus,
    Mode,
    Plasmawave,
    Power,
)
from .exceptions import (
    DeviceNotConnectedError,
    DeviceNotRegisteredError,
    NoDataError,
    RateLimitError,
    UpstreamUnavailableError,
    WinixApiError,
)
from .http import get

_LOGGER = logging.getLogger(__name__)

# Known air quality enum values
_AIR_QUALITY_VALUES = {
    AirQuality.GOOD,
    AirQuality.FAIR,
    AirQuality.POOR,
    AirQuality.VERY_POOR,
}


class WinixDeviceClient:
    """Controls a single Winix device via the unauthenticated IoT API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        device_id: str,
        identity_id: str,
    ) -> None:
        if not identity_id:
            raise ValueError("WinixDeviceClient requires a non-empty identity_id")
        self._session = session
        self._device_id = device_id
        self._identity_id = identity_id

    @property
    def device_id(self) -> str:
        return self._device_id

    async def is_connected(self) -> bool:
        """Whether the device is currently online with Winix."""
        data = await self._get(URL_DEVICE_CONNECTION.format(device_id=self._device_id))
        body = data.get("body")
        return isinstance(body, dict) and body.get("connYn") == "Y"

    async def get_status(self) -> DeviceStatus:
        """Fetch the current device status."""
        return self.parse_status(await self.get_raw_attributes())

    @classmethod
    def parse_status(cls, attrs: Mapping[str, str]) -> DeviceStatus:
        """Build a DeviceStatus from raw status attributes."""
        return DeviceStatus(**{**_STATUS_DEFAULTS, **cls.parse_status_fields(attrs)})

    @classmethod
    def parse_status_fields(cls, attrs: Mapping[str, str]) -> dict[str, Any]:
        """The DeviceStatus fields these attributes carry, for reports that hold only a few."""
        fields = {
            name: parse(attrs[attribute])
            for name, (attribute, parse) in _FIELD_PARSERS.items()
            if attribute in attrs
        }
        if Attribute.AIR_QUALITY in attrs or Attribute.AQI in attrs:
            fields["air_quality"] = cls._parse_air_quality(attrs)
        return fields

    async def request_status(self) -> None:
        """Ask the purifier to send its status over the live connection.

        Success only means Winix accepted the request.
        """
        data = await self._get(URL_DEVICE_REQUEST_STATUS.format(device_id=self._device_id))
        result_message = data["headers"]["resultMessage"]
        if "not connected" in result_message.lower():
            raise DeviceNotConnectedError(result_message, result_message=result_message)
        if "not registered" in result_message.lower():
            raise DeviceNotRegisteredError(result_message, result_message=result_message)
        if _is_error(result_message):
            raise WinixApiError(
                f"Status request error: {result_message}",
                result_message=result_message,
            )

    async def get_raw_attributes(self) -> dict[str, str]:
        """Fetch the raw status attributes."""
        data = await self._get(URL_DEVICE_STATUS.format(device_id=self._device_id))
        result_message = data["headers"]["resultMessage"]

        if "no data" in result_message.lower():
            raise NoDataError("no data", result_message=result_message)
        if _is_error(result_message):
            raise WinixApiError(
                f"Device status error: {result_message}",
                result_message=result_message,
            )

        body = data.get("body")
        rows = body.get("data") if isinstance(body, dict) else None
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise NoDataError("empty status body")

        return rows[0].get("attributes") or {}

    async def set_power(self, value: Power) -> None:
        """Set device power state."""
        _LOGGER.debug("client:set_power(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.POWER, value)

    async def set_mode(self, value: Mode) -> None:
        """Set device mode (auto/manual)."""
        _LOGGER.debug("client:set_mode(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.MODE, value)

    async def set_airflow(self, value: Airflow) -> None:
        """Set fan airflow speed."""
        _LOGGER.debug("client:set_airflow(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.AIRFLOW, value)

    async def set_plasmawave(self, value: Plasmawave) -> None:
        """Set plasmawave state."""
        _LOGGER.debug("client:set_plasmawave(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.PLASMAWAVE, value)

    async def set_brightness(self, value: str) -> None:
        """Set display brightness (C610+)."""
        _LOGGER.debug("client:set_brightness(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.BRIGHTNESS, value)

    async def set_child_lock(self, value: str) -> None:
        """Set child lock state (C610+)."""
        _LOGGER.debug("client:set_child_lock(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.CHILD_LOCK, value)

    async def set_timer(self, value: str) -> None:
        """Set power-off timer."""
        _LOGGER.debug("client:set_timer(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.TIMER, value)

    async def set_pollution_lamp(self, value: str) -> None:
        """Set pollution lamp (AQI indicator LED)."""
        _LOGGER.debug("client:set_pollution_lamp(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.POLLUTION_LAMP, value)

    async def set_uv(self, value: str) -> None:
        """Set UV."""
        _LOGGER.debug("client:set_uv(%s) device=%s", value, self._device_id)
        await self._set_attribute(Attribute.UV, value)

    async def _set_attribute(self, attribute: str, value: str) -> None:
        """Send a control command to the device."""
        url = URL_DEVICE_CONTROL.format(
            device_id=self._device_id,
            identity_id=self._identity_id,
            attribute=attribute,
            value=value,
        )
        try:
            data = await self._get(url)
        except UpstreamUnavailableError as err:
            # Writes are idempotent, so one retry rides out a Winix blip safely.
            _LOGGER.debug("client:set %s=%s failed (%s), retrying", attribute, value, err)
            await asyncio.sleep(CONTROL_RETRY_DELAY_SECONDS)
            data = await self._get(url)

        result_message = data["headers"]["resultMessage"]
        if _is_error(result_message):
            raise WinixApiError(
                f"Device control error: {result_message}",
                result_message=result_message,
            )

    async def _get(self, url: str) -> dict[str, Any]:
        """GET a Winix IoT endpoint, raising a typed error for each failure kind."""
        try:
            async with get(self._session, url) as resp:
                if resp.status in (403, 429):
                    raise RateLimitError(
                        f"HTTP {resp.status}",
                        retry_after=_parse_retry_after(resp.headers.get("Retry-After")),
                    )
                if resp.status >= 500:
                    raise UpstreamUnavailableError(f"HTTP {resp.status}")
                if resp.status != 200:
                    raise WinixApiError(f"HTTP {resp.status}")
                data: Any = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise UpstreamUnavailableError(f"{type(err).__name__}: {err}") from err
        except ValueError as err:
            raise UpstreamUnavailableError("malformed response (invalid JSON)") from err

        headers = data.get("headers") if isinstance(data, dict) else None
        if not isinstance(headers, dict) or not isinstance(headers.get("resultMessage"), str):
            raise UpstreamUnavailableError("malformed response (missing headers.resultMessage)")
        result: dict[str, Any] = data
        return result

    @staticmethod
    def _parse_air_quality(attrs: Mapping[str, str]) -> AirQuality | None:
        """Parse air quality from raw attribute, handling both enum and float values."""
        raw = attrs.get(Attribute.AIR_QUALITY) or attrs.get(Attribute.AQI) or ""

        # Direct enum match
        if raw in _AIR_QUALITY_VALUES:
            return AirQuality(raw)

        # Float-based mapping (some devices report a decimal value)
        try:
            quality = float(raw)
        except (ValueError, TypeError):
            return None

        if quality >= 3.1:
            return AirQuality.VERY_POOR
        if quality >= 2.1:
            return AirQuality.POOR
        if quality >= 1.1:
            return AirQuality.FAIR
        return AirQuality.GOOD


def _int_or_none(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _enum[E: StrEnum](cls: type[E], raw: str | None, default: E) -> E:
    """Parse an enum value, falling back on codes this integration doesn't know yet."""
    if raw is None:
        return default
    try:
        return cls(raw)
    except ValueError:
        _LOGGER.debug("client: unknown %s value %r, using %s", cls.__name__, raw, default)
        return default


_STATUS_DEFAULTS: dict[str, Any] = {
    "power": Power.OFF,
    "mode": Mode.AUTO,
    "airflow": Airflow.LOW,
    "plasmawave": Plasmawave.OFF,
    "filter_hours": 0,
}

_FIELD_PARSERS: dict[str, tuple[Attribute, Callable[[str], Any]]] = {
    "power": (Attribute.POWER, lambda raw: _enum(Power, raw, Power.OFF)),
    "mode": (Attribute.MODE, lambda raw: _enum(Mode, raw, Mode.AUTO)),
    "airflow": (Attribute.AIRFLOW, lambda raw: _enum(Airflow, raw, Airflow.LOW)),
    "plasmawave": (Attribute.PLASMAWAVE, lambda raw: _enum(Plasmawave, raw, Plasmawave.OFF)),
    "filter_hours": (Attribute.FILTER_HOURS, lambda raw: _int_or_none(raw) or 0),
    "air_qvalue": (Attribute.AIR_QVALUE, _int_or_none),
    "ambient_light": (Attribute.AMBIENT_LIGHT, _int_or_none),
    "pm1": (Attribute.PM1, _int_or_none),
    "pm25": (Attribute.PM25, _int_or_none),
    "pm10": (Attribute.PM10, str),
    "co2": (Attribute.CO2, _int_or_none),
    "fan_rpm": (Attribute.FAN_RPM, _int_or_none),
    "purification_index": (Attribute.PURIFICATION_INDEX, _int_or_none),
    "timer": (Attribute.TIMER, _int_or_none),
    "child_lock": (Attribute.CHILD_LOCK, str),
    "brightness": (Attribute.BRIGHTNESS, str),
    "pollution_lamp": (Attribute.POLLUTION_LAMP, str),
    "uv": (Attribute.UV, str),
    "filter_door": (Attribute.FILTER_DOOR, str),
    "filter_detect": (Attribute.FILTER_DETECT, str),
}


def _parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _is_error(result_message: str) -> bool:
    """Check if an API response message indicates an error."""
    if not result_message:
        return False
    lower = result_message.lower()
    return any(err in lower for err in ("no data", "not valid", "not registered", "not connected"))
