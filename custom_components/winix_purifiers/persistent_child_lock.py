"""Puts a purifier's child lock back when the purifier drops it by powering off."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Protocol

from .api import Power

_LOGGER = logging.getLogger(__name__)

LOCKED = "1"


class PersistentLock(Protocol):
    def is_on(self) -> bool: ...

    def turn_on(self) -> None: ...

    def turn_off(self) -> None: ...

    def asked(self, changes: Mapping[str, Any]) -> None:
        """Call when anything but this asks the purifier to change."""
        ...

    def reported(self) -> None:
        """Call for every report, after applying it, and when the purifier can't be reached."""
        ...

    def settled(self) -> None:
        """Call when everything asked of the purifier has been sent or given up on."""
        ...


class LockedPurifier(Protocol):
    def current(self) -> Mapping[str, Any] | None:
        """What the purifier last reported, or nothing while it can't be reached."""
        ...

    def busy(self) -> bool:
        """Commands are waiting to go out or on their way."""
        ...

    def lock(self) -> None: ...


class PersistentLockStore(Protocol):
    def load(self) -> dict[str, Any] | None: ...

    def save(self, state: dict[str, Any] | None) -> None: ...


class PersistentChildLock:
    def __init__(self, name: str, purifier: LockedPurifier, store: PersistentLockStore) -> None:
        self._name = name
        self._purifier = purifier
        self._store = store
        self._state = store.load()
        # Running and locked at the last report. An unlock only counts as meant from there.
        self._was_running_locked = False
        # The power state the lock was last put back in, so a purifier that won't take it
        # is asked once per power change.
        self._tried: Any = None

    def is_on(self) -> bool:
        return self._state is not None

    def turn_on(self) -> None:
        if self._state is not None:
            return
        current = self._purifier.current() or {}
        self._remember(current.get("child_lock") == LOCKED)

    def turn_off(self) -> None:
        self._state = None
        self._tried = None
        self._store.save(None)

    def asked(self, changes: Mapping[str, Any]) -> None:
        if self._state is None or "child_lock" not in changes:
            return
        self._tried = None
        self._remember(changes["child_lock"] == LOCKED)

    def reported(self) -> None:
        current = self._purifier.current()
        was_running_locked = self._was_running_locked
        running = current is not None and current.get("power") == Power.ON
        locked = current is not None and current.get("child_lock") == LOCKED
        self._was_running_locked = running and locked
        if self._state is None or current is None:
            return

        if locked:
            self._tried = None
            self._remember(True)
            return
        if running and was_running_locked:
            self._remember(False)
            return
        self._put_back()

    def settled(self) -> None:
        self._put_back()

    def _put_back(self) -> None:
        current = self._purifier.current()
        if self._state is None or current is None or self._purifier.busy():
            return
        if not self._state["locked"] or current.get("child_lock") == LOCKED:
            return
        power = current.get("power")
        if self._tried == power:
            return
        self._tried = power
        _LOGGER.info("%s: persistent child lock is putting the child lock back", self._name)
        self._purifier.lock()

    def _remember(self, locked: bool) -> None:
        if self._state == {"locked": locked}:
            return
        self._state = {"locked": locked}
        self._store.save(self._state)
