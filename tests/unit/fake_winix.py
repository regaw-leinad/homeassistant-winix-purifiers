"""Fake Winix APIs served through Home Assistant's mocked aiohttp session.

Responses mirror what us.api.winix-iot.com returns for real devices.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.winix_purifiers.api.crypto import encrypt

from .fake_live import FakeLive

_URL = re.compile(r"^https://us\.api\.winix-iot\.com/common/")
_CONNECTION = re.compile(r"/common/event/connsttus/devices/(?P<device>[^/]+)$")
_STATUS = re.compile(r"/common/event/sttus/devices/(?P<device>[^/]+)$")
_REQUEST = re.compile(r"/common/event/reqsttus/devices/(?P<device>[^/]+)$")
_CONTROL = re.compile(
    r"/common/control/devices/(?P<device>[^/]+)/(?P<identity>[^/]+)/(?P<attr>\w+):(?P<value>\w+)$"
)


@dataclass(frozen=True)
class Blocked:
    """Winix's rate limit answer: 429 with a Retry-After."""

    retry_after: int


# A failure is an HTTP status, a rate limit block, an exception to raise, or a raw 200 body.
Failure = int | Blocked | BaseException | dict[str, Any] | str


@dataclass
class FakeDevice:
    device_id: str
    attributes: dict[str, str]
    connected: bool = True
    # False for a purifier that Winix accepts live requests for but that never replies.
    answers_live: bool = True
    # A C710 reports its child lock off with the power, and takes it again while off.
    clears_child_lock_when_off: bool = False
    awake_plasmawave: str = "1"
    # How many more commands per attribute Winix accepts but the purifier does not apply.
    drops: dict[str, int] = field(default_factory=dict)
    failures: dict[str, list[Failure]] = field(default_factory=dict)
    sticky_failures: dict[str, Failure] = field(default_factory=dict)


class FakeWinix:
    """In-memory Winix IoT API for a set of devices."""

    def __init__(self, aioclient_mock: AiohttpClientMocker) -> None:
        self.devices: dict[str, FakeDevice] = {}
        self.requests: list[tuple[str, str]] = []
        self.writes: list[tuple[str, str, str]] = []
        # Set to have purifiers publish their status like real ones do.
        self.live: FakeLive | None = None
        aioclient_mock.get(_URL, side_effect=self._handle)

    def add_device(self, device_id: str, attributes: dict[str, str]) -> FakeDevice:
        device = FakeDevice(device_id, dict(attributes))
        self.devices[device_id] = device
        return device

    def fail(self, device_id: str, endpoint: str, *failures: Failure) -> None:
        """Answer the next calls to endpoint with failures.

        endpoint is connection, status, control, or control:<attribute> for one attribute.
        """
        self.devices[device_id].failures.setdefault(endpoint, []).extend(failures)

    def fail_until_healed(self, device_id: str, endpoint: str, failure: Failure) -> None:
        self.devices[device_id].sticky_failures[endpoint] = failure

    def heal(self, device_id: str) -> None:
        device = self.devices[device_id]
        device.failures.clear()
        device.sticky_failures.clear()

    def count(self, device_id: str, endpoint: str) -> int:
        return sum(1 for d, e in self.requests if d == device_id and e == endpoint)

    async def _handle(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        endpoint, match = _route(url.path)
        device = self.devices[match["device"]]
        self.requests.append((device.device_id, endpoint))

        keys = [f"control:{match['attr']}", endpoint] if endpoint == "control" else [endpoint]
        for key in keys:
            queued = device.failures.get(key)
            failure = queued.pop(0) if queued else device.sticky_failures.get(key)
            if failure is not None:
                return _failure_response(method, url, failure)

        if endpoint == "connection":
            return _json(method, url, _connection_body(device))
        if endpoint == "status":
            return _json(method, url, _status_body(device))
        if endpoint == "request":
            if not device.connected:
                return _json(method, url, _envelope("F100", "device not connected"))
            self.publish_status(device)
            return _json(method, url, _envelope("S100", ""))

        self.writes.append((device.device_id, match["attr"], match["value"]))
        dropped = device.drops.get(match["attr"], 0) > 0
        if dropped:
            device.drops[match["attr"]] -= 1
        if device.connected and not dropped:
            _sleep_or_wake(device, match["attr"], match["value"])
            device.attributes[match["attr"]] = match["value"]
            # Real devices drop out of Auto when airflow is written directly.
            if match["attr"] == "A04" and device.attributes.get("A03") == "01":
                device.attributes["A03"] = "02"
            if (
                match["attr"] == "A02"
                and match["value"] == "0"
                and device.clears_child_lock_when_off
            ):
                device.attributes["A08"] = "0"
            self.publish_status(device)
        return _json(method, url, _envelope("S100", ""))

    def publish_status(self, device: FakeDevice) -> None:
        if self.live and device.answers_live:
            self.live.status(device.device_id, device.attributes)


def _sleep_or_wake(device: FakeDevice, attribute: str, value: str) -> None:
    """A C545 turns PlasmaWave off for sleep speed and back to what it was when it leaves."""
    attributes = device.attributes
    if "A07" not in attributes:
        return
    sleeping = attributes.get("A04") == "06"
    if attribute == "A04" and value == "06" and not sleeping:
        device.awake_plasmawave = attributes["A07"]
        attributes["A07"] = "0"
    elif sleeping and attribute == "A03" and value == "01":
        attributes["A04"] = "01"
        attributes["A07"] = device.awake_plasmawave
    elif sleeping and attribute == "A04" and value != "06":
        attributes["A07"] = device.awake_plasmawave


def _route(path: str) -> tuple[str, re.Match[str]]:
    for endpoint, pattern in (
        ("connection", _CONNECTION),
        ("status", _STATUS),
        ("request", _REQUEST),
        ("control", _CONTROL),
    ):
        if match := pattern.search(path):
            return endpoint, match
    raise AssertionError(f"unexpected Winix path {path}")


def _connection_body(device: FakeDevice) -> dict[str, Any]:
    if device.connected:
        response = _envelope("S100", "device connected")
    else:
        response = _envelope("F100", "device not connected")
    response["body"] = {"deviceId": device.device_id, "connYn": "Y" if device.connected else "N"}
    return response


def _status_body(device: FakeDevice) -> dict[str, Any]:
    if not device.connected:
        body = _envelope("S100", "no data")
        body["body"] = {}
        return body
    body = _envelope("S100", "")
    body["body"] = {
        "deviceId": device.device_id,
        "totalCnt": 1,
        "data": [{"apiNo": "A210", "modelId": "C545", "attributes": dict(device.attributes)}],
    }
    return body


def _envelope(code: str, message: str) -> dict[str, Any]:
    return {"statusCode": 200, "headers": {"resultCode": code, "resultMessage": message}}


def _json(method: str, url: Any, body: dict[str, Any]) -> AiohttpClientMockResponse:
    return AiohttpClientMockResponse(method=method, url=url, json=body)


def _failure_response(method: str, url: Any, failure: Failure) -> AiohttpClientMockResponse:
    if isinstance(failure, BaseException):
        return AiohttpClientMockResponse(method=method, url=url, exc=failure)
    if isinstance(failure, int):
        return AiohttpClientMockResponse(
            method=method, url=url, status=failure, json={"message": "Internal server error"}
        )
    if isinstance(failure, Blocked):
        return AiohttpClientMockResponse(
            method=method,
            url=url,
            status=429,
            headers={"Retry-After": str(failure.retry_after)},
            json={"code": 429, "message": "Too many requests. Please try again later."},
        )
    if isinstance(failure, str):
        return AiohttpClientMockResponse(method=method, url=url, text=failure)
    return _json(method, url, failure)


_MOBILE = re.compile(r"^https://us\.mobile\.winix-iot\.com/")


class FakeMobileApi:
    """In-memory Winix mobile API (AES-encrypted bodies) for login handshake and device list."""

    def __init__(self, aioclient_mock: AiohttpClientMocker) -> None:
        self.device_list: list[dict[str, str]] = []
        self.model_groups: list[dict[str, Any]] = []
        self.calls: list[str] = []
        self._failures: dict[str, list[tuple[int, Any]]] = {}
        aioclient_mock.post(_MOBILE, side_effect=self._handle)

    def fail(self, endpoint: str, status: int, body: dict[str, Any] | bytes) -> None:
        """Answer the next call to endpoint (e.g. getDeviceInfoList) with status and body.

        A dict body is encrypted like Winix does; bytes are sent as-is.
        """
        self._failures.setdefault(endpoint, []).append((status, body))

    async def _handle(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        endpoint = url.path.strip("/")
        self.calls.append(endpoint)

        if queued := self._failures.get(endpoint):
            status, body = queued.pop(0)
            content = encrypt(body) if isinstance(body, dict) else body
            return AiohttpClientMockResponse(
                method=method, url=url, status=status, response=content
            )

        body: dict[str, Any] = {"resultCode": "200", "resultMessage": "success"}
        if endpoint == "getDeviceInfoList":
            body["deviceInfoList"] = self.device_list
        if endpoint == "getAllModelGroupInfoList":
            body["modelGroupInfoList"] = self.model_groups
        return AiohttpClientMockResponse(method=method, url=url, response=encrypt(body))
