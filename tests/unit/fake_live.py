"""Fake Winix live connection, standing in for the MQTT broker.

Message shapes mirror what real C545 purifiers publish.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any


class FakeLive:
    """An MqttConnector whose broker is driven by the test."""

    def __init__(self, identity_id: str) -> None:
        self.identity_id = identity_id
        self.connects = 0
        self.connect_failures: list[Exception] = []
        self.client_ids: list[str] = []
        self.urls: list[str] = []
        self.topics: list[str] = []
        self.open = False
        self._on_message: Callable[[str, bytes], None] = lambda topic, payload: None
        self._on_close: Callable[[Exception | None], None] = lambda error: None

    async def connect(
        self,
        url: str,
        client_id: str,
        keepalive: int,
        on_message: Callable[[str, bytes], None],
        on_close: Callable[[Exception | None], None],
    ) -> FakeLive:
        self.connects += 1
        if self.connect_failures:
            raise self.connect_failures.pop(0)
        self.urls.append(url)
        self.client_ids.append(client_id)
        self._on_message = on_message
        self._on_close = on_close
        self.open = True
        return self

    async def subscribe(self, topics: list[str]) -> None:
        self.topics = topics

    async def close(self) -> None:
        self.open = False

    def drop(self, error: Exception | None = None) -> None:
        """The broker or network ends the connection."""
        self.open = False
        self._on_close(error or ConnectionError("connection lost"))

    def publish(self, topic: str, body: Any) -> None:
        if self.open:
            self._on_message(topic, json.dumps(body).encode())

    def status(self, device_id: str, attributes: dict[str, str], api_no: str = "A210") -> None:
        self.publish(
            f"users/{self.identity_id}/Winix/Event/Air01/C545/{device_id}",
            {
                "header": {"deviceId": device_id, "sndDate": "20261221222927890"},
                "values": {
                    "apiNo": api_no,
                    "apiGroup": "001",
                    "deviceGroup": "Air01",
                    "modelId": "C545",
                    "rssi": "-48",
                    "attributes": dict(attributes),
                },
            },
        )

    def sensors(self, device_id: str, attributes: dict[str, str]) -> None:
        self.status(device_id, attributes, api_no="A220")

    def presence(
        self, device_id: str, connected: bool, reason: str = "MQTT_KEEP_ALIVE_TIMEOUT"
    ) -> None:
        state = "connected" if connected else "disconnected"
        body: dict[str, Any] = {"eventType": state, "timestamp": 1797894351601}
        if not connected:
            body["disconnectReason"] = reason
        self.publish(
            f"users/{self.identity_id}/Winix/Conn/AwsEventsPresence/{state}/{device_id}", body
        )
