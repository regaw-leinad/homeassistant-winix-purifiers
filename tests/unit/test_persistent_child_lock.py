"""The persistent child lock on its own, against a purifier that is a plain object."""

from __future__ import annotations

from typing import Any

from custom_components.winix_purifiers.persistent_child_lock import PersistentChildLock

RUNNING_LOCKED = {"power": "1", "child_lock": "1"}
RUNNING_UNLOCKED = {"power": "1", "child_lock": "0"}
OFF_UNLOCKED = {"power": "0", "child_lock": "0"}
OFF_LOCKED = {"power": "0", "child_lock": "1"}


class Purifier:
    def __init__(self, settings: dict[str, Any] | None) -> None:
        self.settings = settings
        self.is_busy = False
        self.locks = 0

    def current(self) -> dict[str, Any] | None:
        return self.settings

    def busy(self) -> bool:
        return self.is_busy

    def lock(self) -> None:
        self.locks += 1


class Store:
    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state = state

    def load(self) -> dict[str, Any] | None:
        return self.state

    def save(self, state: dict[str, Any] | None) -> None:
        self.state = state


def persistent_lock(purifier: Purifier, store: Store | None = None) -> PersistentChildLock:
    return PersistentChildLock("Dining Room", purifier, store or Store())


def report(lock: PersistentChildLock, purifier: Purifier, settings: dict[str, Any] | None) -> None:
    purifier.settings = settings
    lock.reported()


def turned_on(purifier: Purifier, store: Store | None = None) -> PersistentChildLock:
    lock = persistent_lock(purifier, store)
    lock.turn_on()
    lock.reported()
    return lock


def test_is_off_until_turned_on() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = persistent_lock(purifier)
    lock.reported()

    report(lock, purifier, OFF_UNLOCKED)

    assert not lock.is_on()
    assert purifier.locks == 0


def test_locks_again_when_the_lock_drops_with_the_power() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, OFF_UNLOCKED)

    assert purifier.locks == 1


def test_asks_once_while_the_purifier_stays_off() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, OFF_UNLOCKED)
    report(lock, purifier, OFF_UNLOCKED)
    report(lock, purifier, OFF_UNLOCKED)

    assert purifier.locks == 1


def test_asks_again_at_power_on_when_the_lock_did_not_take_while_off() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)
    report(lock, purifier, OFF_UNLOCKED)

    report(lock, purifier, RUNNING_UNLOCKED)
    report(lock, purifier, RUNNING_UNLOCKED)

    assert purifier.locks == 2


def test_a_lock_that_took_while_off_is_left_alone_at_power_on() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)
    report(lock, purifier, OFF_UNLOCKED)

    report(lock, purifier, OFF_LOCKED)
    report(lock, purifier, RUNNING_LOCKED)

    assert purifier.locks == 1


def test_locks_again_on_every_power_off() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    for _ in range(3):
        report(lock, purifier, OFF_UNLOCKED)
        report(lock, purifier, OFF_LOCKED)
        report(lock, purifier, RUNNING_LOCKED)

    assert purifier.locks == 3


def test_an_unlock_on_the_running_purifier_is_kept() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, RUNNING_UNLOCKED)
    report(lock, purifier, OFF_UNLOCKED)
    report(lock, purifier, RUNNING_UNLOCKED)

    assert purifier.locks == 0


def test_an_unlock_while_the_purifier_is_off_is_kept() -> None:
    purifier = Purifier(OFF_LOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, OFF_UNLOCKED)
    report(lock, purifier, RUNNING_UNLOCKED)

    assert purifier.locks == 0


def test_a_lock_turned_on_and_straight_back_off_while_off_is_kept() -> None:
    purifier = Purifier(OFF_UNLOCKED)
    lock = turned_on(purifier)

    lock.asked({"child_lock": "1"})
    report(lock, purifier, OFF_LOCKED)
    lock.asked({"child_lock": "0"})
    report(lock, purifier, OFF_UNLOCKED)
    report(lock, purifier, RUNNING_UNLOCKED)

    assert purifier.locks == 0


def test_an_unlock_asked_for_is_kept() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    lock.asked({"child_lock": "0"})
    report(lock, purifier, RUNNING_UNLOCKED)
    report(lock, purifier, OFF_UNLOCKED)

    assert purifier.locks == 0


def test_a_lock_asked_for_while_off_is_kept_from_then_on() -> None:
    purifier = Purifier(OFF_UNLOCKED)
    lock = turned_on(purifier)

    lock.asked({"child_lock": "1"})
    report(lock, purifier, OFF_LOCKED)
    report(lock, purifier, RUNNING_LOCKED)
    report(lock, purifier, OFF_UNLOCKED)

    assert purifier.locks == 1


def test_other_settings_asked_for_change_nothing() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    lock.asked({"power": "0"})
    report(lock, purifier, OFF_UNLOCKED)

    assert purifier.locks == 1


def test_a_lock_put_on_at_the_purifier_is_kept_too() -> None:
    purifier = Purifier(RUNNING_UNLOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, RUNNING_LOCKED)
    report(lock, purifier, OFF_UNLOCKED)

    assert purifier.locks == 1


def test_a_purifier_never_locked_is_left_unlocked() -> None:
    purifier = Purifier(RUNNING_UNLOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, OFF_UNLOCKED)
    report(lock, purifier, RUNNING_UNLOCKED)

    assert purifier.locks == 0


def test_a_purifier_that_keeps_its_lock_through_power_off_is_never_asked() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, OFF_LOCKED)
    report(lock, purifier, RUNNING_LOCKED)

    assert purifier.locks == 0


def test_waits_for_commands_on_their_way() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)
    purifier.is_busy = True

    report(lock, purifier, OFF_UNLOCKED)
    assert purifier.locks == 0

    purifier.is_busy = False
    lock.settled(failed=False)
    assert purifier.locks == 1


def test_asks_again_at_the_next_report_when_the_lock_command_could_not_be_sent() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)
    report(lock, purifier, OFF_UNLOCKED)

    lock.settled(failed=True)
    assert purifier.locks == 1

    report(lock, purifier, OFF_UNLOCKED)
    assert purifier.locks == 2


def test_locks_again_when_it_was_turned_off_and_on_between_two_reports() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    store = Store()
    lock = turned_on(purifier, store)

    lock.asked({"power": "0"})
    lock.asked({"power": "1"})
    report(lock, purifier, RUNNING_UNLOCKED)

    assert purifier.locks == 1
    assert store.state == {"locked": True}


def test_keeps_an_unlock_on_the_purifier_after_it_was_asked_for_the_power_it_has() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    store = Store()
    lock = turned_on(purifier, store)

    lock.asked({"power": "1"})
    report(lock, purifier, RUNNING_UNLOCKED)

    assert purifier.locks == 0
    assert store.state == {"locked": False}


def test_locks_again_when_the_purifier_comes_back_unlocked() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, None)
    report(lock, purifier, RUNNING_UNLOCKED)

    assert purifier.locks == 1


def test_does_nothing_while_the_purifier_cannot_be_reached() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    report(lock, purifier, None)
    lock.settled(failed=False)

    assert purifier.locks == 0


def test_turning_it_off_stops_it() -> None:
    purifier = Purifier(RUNNING_LOCKED)
    lock = turned_on(purifier)

    lock.turn_off()
    report(lock, purifier, OFF_UNLOCKED)

    assert not lock.is_on()
    assert purifier.locks == 0


def test_remembers_across_a_restart_that_the_purifier_was_locked() -> None:
    store = Store()
    purifier = Purifier(RUNNING_LOCKED)
    turned_on(purifier, store)

    restarted = persistent_lock(purifier, store)
    report(restarted, purifier, OFF_UNLOCKED)

    assert restarted.is_on()
    assert purifier.locks == 1


def test_turning_it_off_is_remembered_across_a_restart() -> None:
    store = Store()
    purifier = Purifier(RUNNING_LOCKED)
    turned_on(purifier, store).turn_off()

    assert not persistent_lock(purifier, store).is_on()
