"""What every way of getting purifier status looks like to the rest of the integration."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from ..api import WinixDeviceClient

AvailabilityCallback = Callable[[bool], None]


@dataclass(frozen=True)
class StatusReport:
    attributes: Mapping[str, str]
    # False when the purifier sent only the values that changed.
    complete: bool


class StatusListener(Protocol):
    def on_status(self, report: StatusReport) -> None: ...

    def on_reachable(self, reachable: bool, reason: str | None = None) -> None:
        """Reason is what Winix gave for a disconnect, when it gave one."""
        ...


@dataclass(frozen=True)
class WatchedDevice:
    name: str
    client: WinixDeviceClient
    listener: StatusListener

    @property
    def device_id(self) -> str:
        return self.client.device_id


class StatusSource(Protocol):
    @property
    def name(self) -> str: ...

    async def start(self, on_available: AvailabilityCallback) -> None: ...

    async def stop(self) -> None: ...

    async def watch(self, device: WatchedDevice) -> None:
        """Resolves once the first reading has arrived or been given up on."""
        ...

    def refresh(self, device_id: str) -> None:
        """Asks for a fresh reading soon, for example after a command."""
        ...
