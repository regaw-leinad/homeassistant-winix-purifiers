"""Fake Winix IoT API served through Home Assistant's mocked aiohttp session.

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

_URL = re.compile(r"^https://us\.api\.winix-iot\.com/common/")
_CONNECTION = re.compile(r"/common/event/connsttus/devices/(?P<device>[^/]+)$")
_STATUS = re.compile(r"/common/event/sttus/devices/(?P<device>[^/]+)$")
_CONTROL = re.compile(
    r"/common/control/devices/(?P<device>[^/]+)/(?P<identity>[^/]+)/(?P<attr>\w+):(?P<value>\w+)$"
)

# A failure is an HTTP status, an exception to raise, or a raw 200 body.
Failure = int | BaseException | dict[str, Any] | str


@dataclass
class FakeDevice:
    device_id: str
    attributes: dict[str, str]
    connected: bool = True
    failures: dict[str, list[Failure]] = field(default_factory=dict)
    sticky_failures: dict[str, Failure] = field(default_factory=dict)


class FakeWinix:
    """In-memory Winix IoT API for a set of devices."""

    def __init__(self, aioclient_mock: AiohttpClientMocker) -> None:
        self.devices: dict[str, FakeDevice] = {}
        self.requests: list[tuple[str, str]] = []
        self.writes: list[tuple[str, str, str]] = []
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

        self.writes.append((device.device_id, match["attr"], match["value"]))
        if device.connected:
            device.attributes[match["attr"]] = match["value"]
            # Real devices drop out of Auto when airflow is written directly.
            if match["attr"] == "A04" and device.attributes.get("A03") == "01":
                device.attributes["A03"] = "02"
        return _json(method, url, _envelope("S100", ""))


def _route(path: str) -> tuple[str, re.Match[str]]:
    for endpoint, pattern in (
        ("connection", _CONNECTION),
        ("status", _STATUS),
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
    if isinstance(failure, str):
        return AiohttpClientMockResponse(method=method, url=url, text=failure)
    return _json(method, url, failure)
