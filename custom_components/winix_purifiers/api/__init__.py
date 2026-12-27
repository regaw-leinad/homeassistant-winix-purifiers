"""Winix API client library."""

from .account import WinixAccount
from .auth import WinixAuth, WinixAuthResponse
from .client import WinixDeviceClient
from .device import (
    Airflow,
    AirQuality,
    Attribute,
    DeviceStatus,
    Mode,
    ModelCapabilities,
    Plasmawave,
    Power,
    WinixDevice,
    WinixModel,
)
from .event_stream import MqttConnection, MqttConnector, WinixEventStream
from .events import (
    WinixAttributesEvent,
    WinixEvent,
    WinixEventApi,
    WinixPresenceEvent,
    parse_event,
)
from .exceptions import (
    DeviceNotConnectedError,
    DeviceNotRegisteredError,
    InvalidCredentialsError,
    MobileSessionInvalidError,
    NoDataError,
    RateLimitError,
    RefreshTokenExpiredError,
    UpstreamUnavailableError,
    WinixApiError,
    WinixAuthError,
    WinixError,
)
from .iot_url import AwsCredentials
from .paho_connector import PahoMqttConnector

__all__ = [
    "Airflow",
    "AirQuality",
    "Attribute",
    "AwsCredentials",
    "DeviceNotConnectedError",
    "DeviceNotRegisteredError",
    "DeviceStatus",
    "InvalidCredentialsError",
    "MobileSessionInvalidError",
    "Mode",
    "ModelCapabilities",
    "MqttConnection",
    "MqttConnector",
    "NoDataError",
    "PahoMqttConnector",
    "Plasmawave",
    "Power",
    "RateLimitError",
    "RefreshTokenExpiredError",
    "UpstreamUnavailableError",
    "WinixAccount",
    "WinixApiError",
    "WinixAttributesEvent",
    "WinixAuth",
    "WinixAuthError",
    "WinixAuthResponse",
    "WinixDevice",
    "WinixModel",
    "WinixDeviceClient",
    "WinixError",
    "WinixEvent",
    "WinixEventApi",
    "WinixEventStream",
    "WinixPresenceEvent",
    "parse_event",
]
