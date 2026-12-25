"""Keeps a purifier at the settings it had when the hold was turned on."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from .api import Mode, Power

_LOGGER = logging.getLogger(__name__)

_HELD = ("power", "mode", "airflow", "plasmawave")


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
    # Restores in a row that leave something changed before the purifier's own value is held.
    max_failed_restores: int = 2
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
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._name = name
        self._purifier = purifier
        self._store = store
        self._timer = timer
        self._settings = settings
        self._now = now
        self._state = store.load()
        self._asking = False
        self._restoring = False
        self._failed_restores = 0
        self._restores: list[float] = []
        self._resting = False

    def is_on(self) -> bool:
        return self._state is not None

    def turn_on(self) -> None:
        if self._state is not None:
            return
        self._state = {}
        self._store.save(self._state)
        # Settings asked for together with the hold are part of what it should keep.
        self._asking = self._purifier.busy()
        if not self._asking:
            self._capture()

    def turn_off(self) -> None:
        self.stop()
        self._state = None
        self._asking = False
        self._restoring = False
        self._failed_restores = 0
        self._restores = []
        self._resting = False
        self._store.save(None)

    def stop(self) -> None:
        self._timer.cancel()

    def asked(self) -> None:
        """Call before anything but the hold asks the purifier to change."""
        if self._state is None:
            return
        self._timer.cancel()
        self._asking = True

    def reported(self) -> None:
        """Call for every report, after applying it."""
        if self._state is None or self._purifier.busy():
            return
        if "held" not in self._state:
            self._capture()
            return
        self._timer.cancel()
        if not self._drift():
            return
        self._timer.start(self._settings.quiet, self._restore)

    def settled(self) -> None:
        """Call when everything asked of the purifier has been sent or given up on."""
        if self._state is None:
            return
        if self._asking:
            self._asking = False
            self._restoring = False
            self._failed_restores = 0
            self._capture()
            return
        if not self._restoring:
            return
        self._restoring = False

        left = self._drift()
        if not left:
            self._failed_restores = 0
            return
        self._failed_restores += 1
        if self._failed_restores < self._settings.max_failed_restores:
            self._timer.start(self._settings.quiet, self._restore)
            return
        self._failed_restores = 0
        _LOGGER.warning(
            "%s: virtual child lock could not put back %s, keeping what the purifier reports",
            self._name,
            ", ".join(left),
        )
        self._capture()

    def _capture(self) -> None:
        current = self._purifier.current()
        if self._state is None or current is None:
            return
        held = {name: current[name] for name in _HELD if current.get(name) is not None}
        self._state = {"held": held}
        self._store.save(self._state)
        _LOGGER.debug("hold:capture %s %s", self._name, held)

    def _restore(self) -> None:
        changes = self._drift()
        if not changes or self._purifier.busy() or self._rests():
            return
        self._restoring = True
        _LOGGER.info(
            "%s: settings changed on the purifier, virtual child lock is putting back %s",
            self._name,
            changes,
        )
        self._purifier.want(changes)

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
        self._timer.start(self._settings.window - (now - self._restores[0]), self._restore)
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
    wanted = {name: value for name, value in held.items() if manual or name != "airflow"}
    if current.get("power") != held.get("power"):
        # An off purifier reports its mode and PlasmaWave as something else. They are checked
        # again once it is on.
        return wanted
    return {name: value for name, value in wanted.items() if current.get(name) != value}
