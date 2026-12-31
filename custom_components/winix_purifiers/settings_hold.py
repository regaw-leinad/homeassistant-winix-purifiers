"""Keeps a purifier at the settings it had when the hold was turned on."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from .api import Airflow, Mode, Power

_LOGGER = logging.getLogger(__name__)

_HELD = ("power", "mode", "airflow", "plasmawave")


class Hold(Protocol):
    def is_on(self) -> bool: ...

    def turn_on(self) -> None: ...

    def turn_off(self) -> None: ...

    def stop(self) -> None: ...

    def asked(self, changes: Mapping[str, Any]) -> None:
        """Call when anything but the hold asks the purifier to change."""
        ...

    def reported(self) -> None:
        """Call for every report, after applying it."""
        ...

    def settled(self, refused: Sequence[str]) -> None:
        """Call when everything asked of the purifier has been sent or given up on.

        Refused are the controls it would not take.
        """
        ...


class HeldPurifier(Protocol):
    def current(self) -> Mapping[str, Any] | None:
        """What the purifier last reported, or nothing while it can't be reached."""
        ...

    def busy(self) -> bool:
        """Commands are waiting to go out or on their way."""
        ...

    def want(self, changes: Mapping[str, Any]) -> None: ...


class HoldStore(Protocol):
    def load(self) -> dict[str, Any] | None: ...

    def save(self, state: dict[str, Any] | None) -> None: ...


class HoldTimer(Protocol):
    def start(self, seconds: float, action: Callable[[], None]) -> None:
        """Replaces whatever was pending."""
        ...

    def cancel(self) -> None: ...


@dataclass(frozen=True)
class HoldSettings:
    # How long the purifier's settings must stay still before they are put back, so a burst
    # of presses is one restore.
    quiet: float = 2
    # Restores in a row the purifier refuses for a setting before its own value is kept.
    max_refusals: int = 2
    # More restores than this within the window and the hold rests until the window has passed.
    max_restores: int = 10
    window: float = 300


class SettingsHold:
    """Puts back what a purifier's buttons change."""

    def __init__(
        self,
        name: str,
        purifier: HeldPurifier,
        store: HoldStore,
        timer: HoldTimer,
        settings: HoldSettings,
        now: Callable[[], float],
    ) -> None:
        self._name = name
        self._purifier = purifier
        self._store = store
        self._timer = timer
        self._settings = settings
        self._now = now
        self._state = store.load()
        # The settings the running timer was started at, so a report that changes none of
        # them does not restart it.
        self._pending: dict[str, Any] | None = None
        # Asked for since the settings were last read. Kept over what the purifier reports.
        self._asks: dict[str, Any] = {}
        # The settings have to be read again: they were just asked for, or never read.
        self._reading = self._state is not None and "held" not in self._state
        self._restoring: dict[str, Any] | None = None
        self._refusals: dict[str, int] = {}
        self._restores: list[float] = []
        self._resting = False

    def is_on(self) -> bool:
        return self._state is not None

    def turn_on(self) -> None:
        if self._state is not None:
            return
        self._state = {}
        self._store.save(self._state)
        self._reading = True
        # Settings asked for together with the hold are part of what it should keep.
        if not self._purifier.busy():
            self._read()

    def turn_off(self) -> None:
        self.stop()
        self._state = None
        self._asks = {}
        self._reading = False
        self._restoring = None
        self._refusals = {}
        self._restores = []
        self._resting = False
        self._store.save(None)

    def stop(self) -> None:
        self._timer.cancel()
        self._pending = None

    def asked(self, changes: Mapping[str, Any]) -> None:
        asked = _pick(changes)
        if self._state is None or not asked:
            return
        self.stop()
        self._asks.update(asked)
        # What a command changes on its own shows in the reports that follow it.
        self._reading = True
        if "held" in self._state:
            self._state = {"held": {**self._state["held"], **asked}}
            self._store.save(self._state)

    def reported(self) -> None:
        if self._state is None or self._purifier.busy():
            return
        self._wait()

    def settled(self, refused: Sequence[str]) -> None:
        if self._state is None:
            return
        if self._restoring is not None:
            self._count(self._restoring, refused)
            self._restoring = None
        self._wait()

    def _wait(self) -> None:
        """Starts the quiet time if there is something to do once the purifier is still."""
        current = self._purifier.current()
        if current is None or not (self._reading or self._drift() or self._missing(current)):
            self.stop()
            return
        pending = _pick(current)
        if pending == self._pending:
            return
        self._pending = pending
        self._timer.start(self._settings.quiet, self._act)

    def _act(self) -> None:
        self._pending = None
        if self._purifier.busy() or (self._reading and not self._read()):
            return
        self._complete()
        self._restore()

    def _read(self) -> bool:
        current = self._purifier.current()
        if self._state is None or current is None:
            return False
        held = self._state.get("held", {})
        kept = {name: held[name] for name in _decides(current) if name in held}
        self._state = {"held": {**kept, **_own(current), **self._asks}}
        self._asks = {}
        self._reading = False
        self._refusals = {}
        self._store.save(self._state)
        _LOGGER.debug("hold:read %s %s", self._name, self._state["held"])
        return True

    def _missing(self, current: Mapping[str, Any]) -> dict[str, Any]:
        held = (self._state or {}).get("held")
        if held is None:
            return {}
        return {name: value for name, value in _own(current).items() if name not in held}

    def _complete(self) -> None:
        """Takes what the purifier was deciding for itself when the settings were read."""
        current = self._purifier.current()
        missing = self._missing(current) if current is not None else {}
        if not missing or self._state is None:
            return
        self._state = {"held": {**self._state["held"], **missing}}
        self._store.save(self._state)

    def _restore(self) -> None:
        changes = self._drift()
        if not changes or self._rests():
            return
        self._restoring = changes
        _LOGGER.info(
            "%s: settings changed on the purifier, virtual child lock is putting back %s",
            self._name,
            changes,
        )
        self._purifier.want(changes)

    def _count(self, restored: Mapping[str, Any], refused: Sequence[str]) -> None:
        """Only a purifier seen keeping its own value counts.

        A failed command or another press is tried again.
        """
        current = self._purifier.current()
        kept: dict[str, Any] = {}
        for control in restored:
            refusals = self._refusals.get(control, 0) + 1 if control in refused else 0
            if refusals == 0 or current is None:
                self._refusals.pop(control, None)
            elif refusals < self._settings.max_refusals:
                self._refusals[control] = refusals
            else:
                self._refusals.pop(control, None)
                kept[control] = current.get(control)
        if not kept or self._state is None or "held" not in self._state:
            return
        self._state = {"held": {**self._state["held"], **kept}}
        self._store.save(self._state)
        _LOGGER.warning(
            "%s: virtual child lock could not put back %s, keeping what the purifier reports",
            self._name,
            ", ".join(kept),
        )

    def _rests(self) -> bool:
        now = self._now()
        self._restores = [at for at in self._restores if now - at < self._settings.window]
        if len(self._restores) < self._settings.max_restores:
            self._resting = False
            self._restores.append(now)
            return False

        if not self._resting:
            self._resting = True
            _LOGGER.warning(
                "%s: virtual child lock put settings back %d times in a row, resting",
                self._name,
                len(self._restores),
            )
        self._timer.start(self._settings.window - (now - self._restores[0]), self._act)
        return True

    def _drift(self) -> dict[str, Any]:
        held = (self._state or {}).get("held")
        current = self._purifier.current()
        if not held or current is None:
            return {}
        return drift(held, current)


def drift(held: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any]:
    """What has to be asked of the purifier to get it back to the held settings."""
    if held.get("power") == Power.OFF:
        return {} if current.get("power") == Power.OFF else {"power": Power.OFF}

    # The purifier picks its own speed in auto.
    manual = held.get("mode") == Mode.MANUAL
    left_to_purifier = _decides(held) if manual else ("airflow",)
    wanted = {name: value for name, value in held.items() if name not in left_to_purifier}
    if current.get("power") != held.get("power"):
        # An off purifier reports its mode and PlasmaWave as something else. They are checked
        # again once it is on.
        return wanted
    own = _decides(current)
    return {
        name: value
        for name, value in wanted.items()
        if name not in own and current.get(name) != value
    }


def _decides(current: Mapping[str, Any]) -> tuple[str, ...]:
    """What the purifier is deciding for itself right now."""
    # At sleep speed the purifier turns PlasmaWave off, and back on when it speeds up.
    return ("plasmawave",) if current.get("airflow") == Airflow.SLEEP else ()


def _own(current: Mapping[str, Any]) -> dict[str, Any]:
    own = _decides(current)
    return {name: value for name, value in _pick(current).items() if name not in own}


def _pick(settings: Mapping[str, Any]) -> dict[str, Any]:
    return {name: settings[name] for name in _HELD if settings.get(name) is not None}
