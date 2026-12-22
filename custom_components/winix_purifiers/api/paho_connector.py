"""MQTT over a signed websocket address, using paho-mqtt."""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from .event_stream import CloseCallback, MqttConnection

_TLS_PORT = 443
_TIMEOUT_SECONDS = 15


class PahoMqttConnector:
    async def connect(
        self,
        url: str,
        client_id: str,
        keepalive: int,
        on_message: Callable[[str, bytes], None],
        on_close: CloseCallback,
    ) -> MqttConnection:
        connection = _PahoConnection(asyncio.get_running_loop(), on_message, on_close)
        await connection.open(url, client_id, keepalive)
        return connection


class _PahoConnection:
    """paho runs its own network thread, so every callback hops back to the event loop."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        on_message: Callable[[str, bytes], None],
        on_close: CloseCallback,
    ) -> None:
        self._loop = loop
        self._on_message = on_message
        self._on_close = on_close
        self._client: mqtt.Client | None = None
        self._connected: asyncio.Future[None] = loop.create_future()
        self._subscriptions: dict[int, asyncio.Future[None]] = {}
        self._closed = False

    async def open(self, url: str, client_id: str, keepalive: int) -> None:
        try:
            self._client = await self._loop.run_in_executor(
                None, self._connect_blocking, url, client_id, keepalive
            )
            async with asyncio.timeout(_TIMEOUT_SECONDS):
                await self._connected
        except BaseException:
            await self.close()
            raise

    async def subscribe(self, topics: list[str]) -> None:
        if not self._client or self._closed:
            raise ConnectionError("not connected")

        result, message_id = self._client.subscribe([(topic, 0) for topic in topics])
        if result != mqtt.MQTT_ERR_SUCCESS or message_id is None:
            raise ConnectionError(f"subscribe failed: {mqtt.error_string(result)}")

        granted: asyncio.Future[None] = self._loop.create_future()
        self._subscriptions[message_id] = granted
        async with asyncio.timeout(_TIMEOUT_SECONDS):
            await granted

    async def close(self) -> None:
        self._closed = True
        client = self._client
        if not client:
            return
        self._client = None
        client.disconnect()
        await self._loop.run_in_executor(None, client.loop_stop)

    def _connect_blocking(self, url: str, client_id: str, keepalive: int) -> mqtt.Client:
        address = urlsplit(url)
        host = address.hostname or ""
        client = mqtt.Client(
            CallbackAPIVersion.VERSION2,
            client_id=client_id,
            transport="websockets",
            protocol=mqtt.MQTTv311,
            clean_session=True,
            # A signed address expires, so a new connection needs a new one from the caller.
            reconnect_on_failure=False,
        )
        client.connect_timeout = _TIMEOUT_SECONDS
        # paho would send "host:443", which doesn't match the signature.
        client.ws_set_options(path=f"{address.path}?{address.query}", headers={"Host": host})
        client.tls_set_context(ssl.create_default_context())
        client.on_connect = self._paho_connect
        client.on_message = self._paho_message
        client.on_subscribe = self._paho_subscribe
        client.on_disconnect = self._paho_disconnect
        client.connect(host, _TLS_PORT, keepalive)
        client.loop_start()
        return client

    def _paho_connect(
        self, client: Any, userdata: Any, flags: Any, reason: Any, props: Any
    ) -> None:
        error = ConnectionError(f"broker refused: {reason}") if reason.is_failure else None
        self._loop.call_soon_threadsafe(_settle, self._connected, error)

    def _paho_message(self, client: Any, userdata: Any, message: mqtt.MQTTMessage) -> None:
        self._loop.call_soon_threadsafe(self._on_message, message.topic, message.payload)

    def _paho_subscribe(
        self, client: Any, userdata: Any, message_id: int, reasons: list[Any], props: Any
    ) -> None:
        refused = any(reason.is_failure for reason in reasons)
        error = ConnectionError("broker refused the subscription") if refused else None
        self._loop.call_soon_threadsafe(self._subscribed, message_id, error)

    def _paho_disconnect(
        self, client: Any, userdata: Any, flags: Any, reason: Any, props: Any
    ) -> None:
        error = ConnectionError(f"disconnected: {reason}") if reason.is_failure else None
        self._loop.call_soon_threadsafe(self._disconnected, error)

    def _subscribed(self, message_id: int, error: Exception | None) -> None:
        granted = self._subscriptions.pop(message_id, None)
        if granted:
            _settle(granted, error)

    def _disconnected(self, error: Exception | None) -> None:
        closed_by_us = self._closed
        self._closed = True
        failure = error or ConnectionError("disconnected")
        _settle(self._connected, failure)
        for granted in self._subscriptions.values():
            _settle(granted, failure)
        self._subscriptions.clear()

        client, self._client = self._client, None
        if client:
            self._loop.run_in_executor(None, client.loop_stop)
        if not closed_by_us:
            self._on_close(error)


def _settle(future: asyncio.Future[None], error: Exception | None) -> None:
    if future.done():
        return
    if error:
        future.set_exception(error)
        return
    future.set_result(None)
