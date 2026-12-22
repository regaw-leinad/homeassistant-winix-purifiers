"""Keeps values that were just commanded from being undone by reports that predate the command."""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class _Hold:
    value: Any
    until: float


class CommandHold:
    def __init__(self, settle_seconds: float) -> None:
        self._settle_seconds = settle_seconds
        self._holds: dict[str, _Hold] = {}

    def hold(self, commanded: Mapping[str, Any]) -> None:
        until = time.monotonic() + self._settle_seconds
        for name, value in commanded.items():
            self._holds[name] = _Hold(value, until)

    def accept(self, report: Mapping[str, Any]) -> dict[str, Any]:
        """Returns the report without the values that contradict a command still being held."""
        accepted = dict(report)
        now = time.monotonic()

        for name, held in list(self._holds.items()):
            if now >= held.until:
                del self._holds[name]
                continue
            if name not in report:
                continue
            if report[name] == held.value:
                del self._holds[name]
                continue
            del accepted[name]

        return accepted
