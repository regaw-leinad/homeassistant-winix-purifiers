"""Holds what was asked of a purifier and sends one command at a time until its reports match."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

_LOGGER = logging.getLogger(__name__)

# Power first: a purifier that is off ignores everything else.
_ORDER = (
    "power",
    "mode",
    "airflow",
    "plasmawave",
    "child_lock",
    "pollution_lamp",
    "uv",
    "brightness",
    "timer",
)


class Purifier(Protocol):
    def reported(self) -> Mapping[str, Any]: ...

    async def send(self, control: str, value: Any) -> None: ...

    def assume(self, control: str, value: Any) -> None:
        """Nothing could confirm the command, so take it as applied."""
        ...


class ControlListener(Protocol):
    def changed(self) -> None:
        """What should be shown changed without a report from the purifier."""
        ...

    def check(self) -> None:
        """Commands went out. Ask the purifier for a fresh reading."""
        ...

    def settled(self, refused: Sequence[str], failed: bool) -> None:
        """Everything asked for has been sent or given up on.

        Refused are the controls the purifier kept its own value for.
        """
        ...


@dataclass(frozen=True)
class ControlSettings:
    # Lets the actions of one automation arrive before the first command goes out.
    start_delay: float = 0.25
    # How long to wait for the purifier's report before sending the next command anyway.
    report_timeout: float = 3
    # How long to wait for the fresh reading that checks commands no report confirmed.
    check_timeout: float = 6
    max_attempts: int = 3


class NotAppliedError(Exception):
    """The purifier was sent a value and kept reporting another."""


@dataclass
class _Wait:
    controls: frozenset[str]
    answers: Callable[[], bool]
    arrived: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class _Request:
    controls: frozenset[str]
    done: asyncio.Future[None]


class ControlLoop:
    def __init__(
        self,
        purifier: Purifier,
        listener: ControlListener,
        settings: ControlSettings,
    ) -> None:
        self._purifier = purifier
        self._listener = listener
        self._settings = settings
        self._target: dict[str, Any] = {}
        self._attempts: dict[str, int] = {}
        self._unconfirmed: dict[str, Any] = {}
        self._refused: list[str] = []
        self._failed = False
        self._requests: list[_Request] = []
        self._task: asyncio.Task[None] | None = None
        self._wait: _Wait | None = None
        self._last_write = 0.0

    async def want(self, changes: Mapping[str, Any], drop: Iterable[str] = ()) -> None:
        """Returns once the commands are out. Raises what Winix raised, or NotAppliedError."""
        for control in drop:
            self._target.pop(control, None)
        self._target.update(changes)
        for control in changes:
            self._attempts.pop(control, None)
        self._listener.changed()

        loop = asyncio.get_running_loop()
        self._last_write = loop.time()
        request = _Request(frozenset(changes), loop.create_future())
        self._requests.append(request)
        if self._task is None:
            self._task = loop.create_task(self._run())
        await request.done

    def busy(self) -> bool:
        return self._task is not None

    def wanted(self) -> dict[str, Any]:
        return dict(self._target)

    def reported(self, names: Iterable[str]) -> None:
        """Call for every report, after applying it, with the names of the values it carried."""
        wait = self._wait
        if wait and not wait.controls.isdisjoint(names) and wait.answers():
            wait.arrived.set()

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
        # A task cancelled before its first step never runs its own cleanup.
        self._target = {}
        self._finish(lambda request: True, asyncio.CancelledError())

    async def _run(self) -> None:
        error: BaseException | None = None
        try:
            await self._writes_stop()
            while await self._send_all():
                self._listener.check()
                if not self._unconfirmed:
                    break
                reading = self._listen(self._unconfirmed, lambda: True)
                if not await self._arrives(reading, self._settings.check_timeout):
                    self._assume_unconfirmed()
                self._unconfirmed.clear()
        except BaseException as err:
            error = err
            raise
        finally:
            self._target = {}
            self._attempts.clear()
            self._unconfirmed.clear()
            self._task = None
            self._finish(lambda request: True, error)
            self._listener.changed()
            refused, self._refused = self._refused, []
            failed, self._failed = self._failed, False
            if not isinstance(error, asyncio.CancelledError):
                self._listener.settled(refused, failed)

    async def _writes_stop(self) -> None:
        loop = asyncio.get_running_loop()
        while (remaining := self._last_write + self._settings.start_delay - loop.time()) > 0:
            await asyncio.sleep(remaining)

    async def _send_all(self) -> bool:
        sent = False
        while control := self._next():
            sent = await self._step(control) or sent
        return sent

    def _next(self) -> str | None:
        reported = self._purifier.reported()
        for control in _ORDER:
            if control not in self._target:
                continue
            value = self._target[control]
            if value != reported.get(control) and value != self._unconfirmed.get(control):
                return control
        return None

    async def _step(self, control: str) -> bool:
        value = self._target[control]
        attempt = self._attempts.get(control, 0) + 1

        if attempt > self._settings.max_attempts:
            del self._target[control]
            self._refused.append(control)
            self._finish(
                lambda request: control in request.controls,
                NotAppliedError(f"{control} stayed at {self._purifier.reported().get(control)}"),
            )
            self._listener.changed()
            return False
        self._attempts[control] = attempt

        try:
            _LOGGER.debug("control:send %s=%s (try %d)", control, value, attempt)
            # A purifier silently drops a command that follows another too closely. Its report
            # says it is ready. A report of another value may predate the command, so only the
            # fresh reading decides that it was dropped.
            report = self._listen(
                [control], lambda: self._purifier.reported().get(control) == value
            )
            await self._purifier.send(control, value)
            if not await self._arrives(report, self._settings.report_timeout):
                self._unconfirmed[control] = value
        except Exception as err:  # noqa: BLE001 - handed to whoever asked
            self._wait = None
            self._failed = True
            self._target = {}
            self._assume_unconfirmed()
            self._finish(lambda request: True, err)
            self._listener.changed()
        return True

    def _assume_unconfirmed(self) -> None:
        for control, value in self._unconfirmed.items():
            self._purifier.assume(control, value)
        self._unconfirmed.clear()

    def _listen(self, controls: Iterable[str], answers: Callable[[], bool]) -> _Wait:
        self._wait = _Wait(frozenset(controls), answers)
        return self._wait

    async def _arrives(self, wait: _Wait, timeout: float) -> bool:
        try:
            async with asyncio.timeout(timeout):
                await wait.arrived.wait()
        except TimeoutError:
            return False
        finally:
            self._wait = None
        return True

    def _finish(self, which: Callable[[_Request], bool], error: BaseException | None) -> None:
        finished = [request for request in self._requests if which(request)]
        self._requests = [request for request in self._requests if not which(request)]
        for request in finished:
            if request.done.done():
                continue
            if isinstance(error, asyncio.CancelledError):
                request.done.cancel()
            elif error:
                request.done.set_exception(error)
            else:
                request.done.set_result(None)
