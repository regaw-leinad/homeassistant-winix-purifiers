"""The api package's live connection: message parsing, URL signing and the event stream."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.winix_purifiers.api import (
    AwsCredentials,
    WinixAttributesEvent,
    WinixEvent,
    WinixEventStream,
    WinixPresenceEvent,
    parse_event,
)
from custom_components.winix_purifiers.api.iot_url import sign_iot_websocket_url

from .conftest import C545_ATTRIBUTES, IDENTITY_ID, aws_credentials
from .fake_live import FakeLive

DEVICE = "F6E5D4C3B2A1_officeroom"
STATUS_TOPIC = f"users/{IDENTITY_ID}/Winix/Event/Air01/C545/{DEVICE}"
PRESENCE_TOPIC = f"users/{IDENTITY_ID}/Winix/Conn/AwsEventsPresence"


def status_body(api_no: str, attributes: dict[str, str]) -> str:
    return json.dumps(
        {
            "header": {"deviceId": DEVICE, "sndDate": "20261221222927890"},
            "values": {
                "apiNo": api_no,
                "apiGroup": "001",
                "deviceGroup": "Air01",
                "modelId": "C545",
                "rssi": "-48",
                "attributes": attributes,
            },
        }
    )


def test_parses_a_full_status_message() -> None:
    event = parse_event(STATUS_TOPIC, status_body("A210", C545_ATTRIBUTES))

    assert event == WinixAttributesEvent(
        device_id=DEVICE,
        product_group="Air01",
        model_id="C545",
        api_no="A210",
        attributes=C545_ATTRIBUTES,
        rssi=-48,
        sent_at=datetime(2026, 12, 21, 22, 29, 27, 890000, tzinfo=UTC),
    )


def test_parses_a_sensor_only_message() -> None:
    event = parse_event(STATUS_TOPIC, status_body("A220", {"S07": "1.0", "S08": "104"}))

    assert isinstance(event, WinixAttributesEvent)
    assert event.api_no == "A220"
    assert event.attributes == {"S07": "1.0", "S08": "104"}


def test_parses_presence_messages() -> None:
    offline = parse_event(
        f"{PRESENCE_TOPIC}/disconnected/{DEVICE}",
        '{"eventType": "disconnected", "timestamp": 1797894351601,'
        ' "disconnectReason": "MQTT_KEEP_ALIVE_TIMEOUT"}',
    )
    online = parse_event(
        f"{PRESENCE_TOPIC}/connected/{DEVICE}",
        '{"eventType": "connected", "timestamp": 1797894389470}',
    )

    assert offline == WinixPresenceEvent(DEVICE, False, 1797894351601, "MQTT_KEEP_ALIVE_TIMEOUT")
    assert online == WinixPresenceEvent(DEVICE, True, 1797894389470, None)


@pytest.mark.parametrize(
    ("topic", "payload"),
    [
        pytest.param(STATUS_TOPIC, "not json", id="not-json"),
        pytest.param(STATUS_TOPIC, "[1, 2]", id="not-an-object"),
        pytest.param(STATUS_TOPIC, '{"values": {"apiNo": "A210"}}', id="no-attributes"),
        pytest.param(STATUS_TOPIC, '{"header": {}}', id="no-values"),
        pytest.param(f"{PRESENCE_TOPIC}/rebooting/{DEVICE}", "{}", id="unknown-presence"),
        pytest.param(f"users/{IDENTITY_ID}/Winix/Other/a/b/{DEVICE}", "{}", id="unknown-kind"),
        pytest.param("some/other/topic", "{}", id="unknown-topic"),
    ],
)
def test_ignores_messages_it_does_not_know(topic: str, payload: str) -> None:
    assert parse_event(topic, payload) is None


def test_signed_url_matches_the_javascript_library() -> None:
    credentials = AwsCredentials("AKIDEXAMPLE", "secret", "tok/en+1=", datetime(1970, 1, 1))

    url = sign_iot_websocket_url(credentials, datetime(2026, 12, 21, 22, 29, 27, tzinfo=UTC))

    assert url == (
        "wss://aw8th5c7y0s10-ats.iot.us-east-1.amazonaws.com/mqtt"
        "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
        "&X-Amz-Credential=AKIDEXAMPLE%2F20261221%2Fus-east-1%2Fiotdevicegateway%2Faws4_request"
        "&X-Amz-Date=20261221T222927Z"
        "&X-Amz-SignedHeaders=host"
        "&X-Amz-Signature=63533e3c1b73ff367bcbb61a61ad3e1d9b35cdb128802a32caa4557a8fcae3c4"
        "&X-Amz-Security-Token=tok%2Fen%2B1%3D"
    )


def account() -> MagicMock:
    account = MagicMock()
    account.identity_id = IDENTITY_ID
    account.get_aws_credentials = AsyncMock(side_effect=aws_credentials)
    return account


def stream(live: FakeLive) -> tuple[WinixEventStream, list[WinixEvent], list[Exception | None]]:
    events: list[WinixEvent] = []
    closes: list[Exception | None] = []
    stream = WinixEventStream(account(), live, "install-1")
    stream.listen(events.append, closes.append)
    return stream, events, closes


async def test_stream_connects_as_this_install_and_subscribes() -> None:
    live = FakeLive(IDENTITY_ID)
    events_stream, _, _ = stream(live)

    await events_stream.connect()

    assert events_stream.connected
    assert live.client_ids == [f"{IDENTITY_ID}/os/android/ids/install-1"]
    assert live.urls[0].startswith("wss://aw8th5c7y0s10-ats.iot.us-east-1.amazonaws.com/mqtt?")
    assert live.topics == [
        f"users/{IDENTITY_ID}/Winix/Event/+/+/+",
        f"users/{IDENTITY_ID}/Winix/Conn/AwsEventsPresence/+/+",
    ]


async def test_stream_delivers_known_messages_only() -> None:
    live = FakeLive(IDENTITY_ID)
    events_stream, events, _ = stream(live)
    await events_stream.connect()

    live.status(DEVICE, C545_ATTRIBUTES)
    live.publish("some/other/topic", {})
    live.presence(DEVICE, False)

    assert [type(event) for event in events] == [WinixAttributesEvent, WinixPresenceEvent]


async def test_stream_reports_a_dropped_connection_and_can_connect_again() -> None:
    live = FakeLive(IDENTITY_ID)
    events_stream, _, closes = stream(live)
    await events_stream.connect()

    live.drop(ConnectionError("gone"))

    assert not events_stream.connected
    assert [str(error) for error in closes] == ["gone"]
    await events_stream.connect()
    assert events_stream.connected
    assert live.connects == 2


async def test_closing_the_stream_does_not_report_a_drop() -> None:
    live = FakeLive(IDENTITY_ID)
    events_stream, _, closes = stream(live)
    await events_stream.connect()

    await events_stream.close()
    live.drop()

    assert not live.open
    assert closes == []


async def test_stream_closes_the_connection_when_subscribing_fails() -> None:
    live = FakeLive(IDENTITY_ID)
    live.subscribe = AsyncMock(side_effect=ConnectionError("refused"))  # type: ignore[method-assign]
    events_stream, _, _ = stream(live)

    with pytest.raises(ConnectionError):
        await events_stream.connect()

    assert not events_stream.connected
    assert not live.open


def test_stream_needs_an_install_id() -> None:
    with pytest.raises(ValueError):
        WinixEventStream(account(), FakeLive(IDENTITY_ID), "")
