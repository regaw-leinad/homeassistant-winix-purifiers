"""Winix's live connection: status and presence messages as purifiers send them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from .events import WinixEvent, event_topics, parse_event
from .iot_url import AwsCredentials, sign_iot_websocket_url

DEFAULT_KEEPALIVE_SECONDS = 30

EventCallback = Callable[[WinixEvent], None]
CloseCallback = Callable[[Exception | None], None]


class EventAccount(Protocol):
    @property
    def identity_id(self) -> str: ...

    async def get_aws_credentials(self) -> AwsCredentials: ...


class MqttConnection(Protocol):
    async def subscribe(self, topics: list[str]) -> None: ...

    async def close(self) -> None: ...


class MqttConnector(Protocol):
    """Opens an MQTT connection. Callbacks must be called on the event loop."""

    async def connect(
        self,
        url: str,
        client_id: str,
        keepalive: int,
        on_message: Callable[[str, bytes], None],
        on_close: CloseCallback,
    ) -> MqttConnection: ...


class WinixEventStream:
    """Does not reconnect or replay missed messages. Call connect() again after a close."""

    def __init__(
        self,
        account: EventAccount,
        connector: MqttConnector,
        client_instance_id: str,
        keepalive_seconds: int = DEFAULT_KEEPALIVE_SECONDS,
    ) -> None:
        """client_instance_id is unique per install: two connections sharing one kick each other."""
        if not client_instance_id:
            raise ValueError("WinixEventStream requires a non-empty client_instance_id")
        self._account = account
        self._connector = connector
        self._client_instance_id = client_instance_id
        self._keepalive = keepalive_seconds
        self._connection: MqttConnection | None = None
        self._attempt = 0
        self._on_event: EventCallback = lambda event: None
        self._on_close: CloseCallback = lambda error: None

    def listen(self, on_event: EventCallback, on_close: CloseCallback) -> None:
        self._on_event = on_event
        self._on_close = on_close

    @property
    def connected(self) -> bool:
        return self._connection is not None

    async def connect(self) -> None:
        if self._connection:
            return

        credentials = await self._account.get_aws_credentials()
        identity_id = self._account.identity_id
        self._attempt += 1
        attempt = self._attempt
        connection = await self._connector.connect(
            sign_iot_websocket_url(credentials),
            # Same shape as the Winix app's client id.
            f"{identity_id}/os/android/ids/{self._client_instance_id}",
            self._keepalive,
            self._handle_message,
            lambda error: self._handle_close(attempt, error),
        )

        try:
            await connection.subscribe(event_topics(identity_id))
        except BaseException:
            await _close_quietly(connection)
            raise
        self._connection = connection

    async def close(self) -> None:
        connection = self._connection
        if not connection:
            return
        self._connection = None
        await connection.close()

    def _handle_message(self, topic: str, payload: bytes) -> None:
        event = parse_event(topic, payload)
        if event:
            self._on_event(event)

    def _handle_close(self, attempt: int, error: Exception | None) -> None:
        if attempt != self._attempt or not self._connection:
            return
        self._connection = None
        self._on_close(error)


async def _close_quietly(connection: MqttConnection) -> None:
    try:
        await connection.close()
    except Exception:  # noqa: BLE001
        return
