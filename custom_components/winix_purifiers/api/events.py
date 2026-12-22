"""Messages Winix pushes over its live connection."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class WinixEventApi(StrEnum):
    STATUS = "A210"
    SENSORS = "A220"
    ERROR = "A230"
    PARAMETERS = "A240"


@dataclass(frozen=True)
class WinixAttributesEvent:
    device_id: str
    product_group: str
    model_id: str
    api_no: str
    attributes: dict[str, str]
    rssi: int | None = None
    # The device's own clock, which drifts.
    sent_at: datetime | None = None


@dataclass(frozen=True)
class WinixPresenceEvent:
    device_id: str
    connected: bool
    timestamp: int | None = None
    disconnect_reason: str | None = None


WinixEvent = WinixAttributesEvent | WinixPresenceEvent


def event_topics(identity_id: str) -> list[str]:
    return [
        f"users/{identity_id}/Winix/Event/+/+/+",
        f"users/{identity_id}/Winix/Conn/AwsEventsPresence/+/+",
    ]


def parse_event(topic: str, payload: bytes | str) -> WinixEvent | None:
    """Parse one message, or None when it isn't one this library knows."""
    # users/<identityId>/Winix/<Event|Conn>/<a>/<b>/<deviceId>
    levels = topic.split("/")
    if len(levels) != 7 or levels[0] != "users" or levels[2] != "Winix":
        return None

    try:
        body = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None

    kind, first, second, device_id = levels[3:]
    if kind == "Event":
        return _parse_attributes(body, first, second, device_id)
    if kind == "Conn" and first == "AwsEventsPresence":
        return _parse_presence(body, second, device_id)
    return None


def _parse_attributes(
    body: dict[str, Any], product_group: str, model_id: str, device_id: str
) -> WinixAttributesEvent | None:
    values = body.get("values")
    if not isinstance(values, dict):
        return None
    api_no = values.get("apiNo")
    attributes = values.get("attributes")
    if not api_no or not isinstance(attributes, dict):
        return None

    header = body.get("header")
    return WinixAttributesEvent(
        device_id=device_id,
        product_group=product_group,
        model_id=model_id,
        api_no=api_no,
        attributes=dict(attributes),
        rssi=_int_or_none(values.get("rssi")),
        sent_at=_parse_send_date(header.get("sndDate") if isinstance(header, dict) else None),
    )


def _parse_presence(body: dict[str, Any], state: str, device_id: str) -> WinixPresenceEvent | None:
    if state not in ("connected", "disconnected"):
        return None

    timestamp = body.get("timestamp")
    reason = body.get("disconnectReason")
    return WinixPresenceEvent(
        device_id=device_id,
        connected=state == "connected",
        timestamp=timestamp if isinstance(timestamp, int) else None,
        disconnect_reason=reason if isinstance(reason, str) else None,
    )


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_send_date(value: Any) -> datetime | None:
    # yyyyMMddHHmmssSSS in UTC
    if not isinstance(value, str) or len(value) != 17 or not value.isdigit():
        return None
    try:
        return datetime.strptime(value + "000", "%Y%m%d%H%M%S%f").replace(tzinfo=UTC)
    except ValueError:
        return None
