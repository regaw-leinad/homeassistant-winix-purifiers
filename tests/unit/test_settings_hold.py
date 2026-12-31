"""The settings hold on its own, against a purifier and a clock the test drives."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pytest

from custom_components.winix_purifiers.api import Airflow, Mode, Plasmawave, Power
from custom_components.winix_purifiers.settings_hold import HoldSettings, SettingsHold, drift

SETTINGS = HoldSettings(quiet=2, max_refusals=2, max_restores=3, window=60)
AUTO: dict[str, Any] = {
    "power": Power.ON,
    "mode": Mode.AUTO,
    "airflow": Airflow.LOW,
    "plasmawave": Plasmawave.ON,
}
MANUAL: dict[str, Any] = {**AUTO, "mode": Mode.MANUAL, "airflow": Airflow.HIGH}
OFF: dict[str, Any] = {**AUTO, "power": Power.OFF, "plasmawave": Plasmawave.OFF}
TO_MANUAL = {"mode": Mode.MANUAL, "airflow": Airflow.HIGH}


class FakeClock:
    """The hold's timer and its clock."""

    def __init__(self) -> None:
        self.now = 0.0
        self._pending: tuple[float, Callable[[], None]] | None = None

    def __call__(self) -> float:
        return self.now

    def start(self, seconds: float, action: Callable[[], None]) -> None:
        self._pending = (self.now + seconds, action)

    def cancel(self) -> None:
        self._pending = None

    def advance(self, seconds: float) -> None:
        until = self.now + seconds
        while self._pending and self._pending[0] <= until:
            self.now, action = self._pending
            self._pending = None
            action()
        self.now = until


class MemoryStore:
    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state = state

    def load(self) -> dict[str, Any] | None:
        return self.state

    def save(self, state: dict[str, Any] | None) -> None:
        self.state = state


class FakePurifier:
    def __init__(self) -> None:
        self.state: dict[str, Any] | None = dict(AUTO)
        self.wants: list[dict[str, Any]] = []
        self.sending = False
        self.clock = FakeClock()
        self.store = MemoryStore()
        self.hold = self.create()

    def create(self, saved: dict[str, Any] | None = None) -> SettingsHold:
        self.store = MemoryStore(saved)
        self.hold = SettingsHold("Office", self, self.store, self.clock, SETTINGS, self.clock)
        return self.hold

    def current(self) -> dict[str, Any] | None:
        return self.state

    def busy(self) -> bool:
        return self.sending

    def want(self, changes: Mapping[str, Any]) -> None:
        self.wants.append(dict(changes))
        self.sending = True

    def report(self, **status: Any) -> None:
        """A button press, the Winix app, or the purifier itself."""
        assert self.state is not None
        self.state.update(status)
        self.hold.reported()

    def ask(self, **changes: Any) -> None:
        """Home Assistant, a scene or an automation."""
        self.hold.asked(changes)
        self.sending = True

    def settle(self, applied: Mapping[str, Any] | None = None, refused: Sequence[str] = ()) -> None:
        """The control loop finishes, having changed these. Without any, the last restore worked."""
        if self.state is not None:
            self.state.update(self.wants[-1] if applied is None else applied)
        self.sending = False
        self.hold.settled(refused)

    def quiet(self) -> None:
        self.clock.advance(SETTINGS.quiet)


@pytest.fixture
def purifier() -> FakePurifier:
    return FakePurifier()


@pytest.fixture
def held(purifier: FakePurifier) -> FakePurifier:
    """A purifier whose hold is on, keeping AUTO."""
    purifier.hold.turn_on()
    return purifier


@pytest.fixture
def manual(purifier: FakePurifier) -> FakePurifier:
    """A purifier whose hold is on, keeping MANUAL."""
    purifier.state = dict(MANUAL)
    purifier.hold.turn_on()
    return purifier


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]


# Turning on and off


def test_is_off_until_turned_on(purifier: FakePurifier) -> None:
    assert not purifier.hold.is_on()

    purifier.report(power=Power.OFF)
    purifier.quiet()
    assert purifier.wants == []
    assert purifier.store.state is None


def test_keeps_the_settings_the_purifier_has_when_turned_on(purifier: FakePurifier) -> None:
    purifier.hold.turn_on()

    assert purifier.hold.is_on()
    assert purifier.store.state == {"held": AUTO}


def test_keeps_only_the_settings_it_holds(purifier: FakePurifier) -> None:
    assert purifier.state is not None
    purifier.state.update(brightness="70", timer=2, air_quality=None)

    purifier.hold.turn_on()

    assert purifier.store.state == {"held": AUTO}


def test_turning_on_again_keeps_the_first_settings(held: FakePurifier) -> None:
    assert held.state is not None
    held.state["plasmawave"] = Plasmawave.OFF

    held.hold.turn_on()

    assert held.store.state == {"held": AUTO}


def test_keeps_settings_asked_for_together_with_it(purifier: FakePurifier) -> None:
    purifier.sending = True
    purifier.hold.turn_on()
    assert purifier.store.state == {}

    purifier.settle(MANUAL)
    purifier.quiet()
    assert purifier.store.state == {"held": MANUAL}
    assert purifier.wants == []


def test_waits_for_the_first_report_when_the_purifier_cannot_be_reached(
    purifier: FakePurifier,
) -> None:
    purifier.state = None
    purifier.hold.turn_on()
    assert purifier.store.state == {}

    purifier.state = dict(MANUAL)
    purifier.hold.reported()
    purifier.quiet()
    assert purifier.store.state == {"held": MANUAL}


def test_forgets_everything_when_turned_off(held: FakePurifier) -> None:
    held.report(power=Power.OFF)
    held.hold.turn_off()
    held.quiet()

    assert not held.hold.is_on()
    assert held.store.state is None
    assert held.wants == []


def test_keeps_new_settings_when_turned_on_again(held: FakePurifier) -> None:
    held.hold.turn_off()
    held.state = dict(MANUAL)
    held.hold.turn_on()

    assert held.store.state == {"held": MANUAL}


def test_turned_off_while_putting_settings_back_does_nothing_more(held: FakePurifier) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.quiet()
    held.hold.turn_off()
    held.settle({})
    held.quiet()

    assert held.wants == [{"plasmawave": Plasmawave.ON}]
    assert held.store.state is None


def test_stop_cancels_a_restore_that_was_waiting(held: FakePurifier) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.hold.stop()
    held.quiet()

    assert held.wants == []
    assert held.hold.is_on()


def test_carries_on_after_a_restart(purifier: FakePurifier) -> None:
    hold = purifier.create({"held": dict(MANUAL)})
    assert hold.is_on()

    purifier.report()
    purifier.quiet()
    assert purifier.wants == [TO_MANUAL]


def test_restart_with_settings_saved_as_plain_text(purifier: FakePurifier) -> None:
    purifier.create({"held": {"power": "1", "mode": "02", "airflow": "03", "plasmawave": "1"}})

    purifier.report()
    purifier.quiet()
    assert purifier.wants == [TO_MANUAL]


def test_restart_before_anything_was_kept_keeps_the_first_report(purifier: FakePurifier) -> None:
    purifier.create({})
    assert purifier.hold.is_on()

    purifier.report()
    purifier.quiet()
    assert purifier.store.state == {"held": AUTO}


# A change on the purifier


def test_a_change_is_put_back_once_the_purifier_has_been_still(held: FakePurifier) -> None:
    held.report(plasmawave=Plasmawave.OFF)

    held.clock.advance(SETTINGS.quiet - 0.001)
    assert held.wants == []

    held.clock.advance(0.001)
    assert held.wants == [{"plasmawave": Plasmawave.ON}]


def test_a_burst_of_presses_is_put_back_once(held: FakePurifier) -> None:
    held.report(mode=Mode.MANUAL, airflow=Airflow.LOW)
    held.clock.advance(1.5)
    held.report(airflow=Airflow.MEDIUM)
    held.clock.advance(1.5)
    held.report(airflow=Airflow.HIGH)
    held.clock.advance(1.5)
    assert held.wants == []

    held.quiet()
    assert held.wants == [{"mode": Mode.AUTO}]


def test_sends_nothing_when_the_purifier_is_back_before_the_quiet_time_ends(
    held: FakePurifier,
) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.clock.advance(1)
    held.report(plasmawave=Plasmawave.ON)
    held.quiet()

    assert held.wants == []


def test_a_report_that_changes_no_setting_does_not_start_the_quiet_time_over(
    held: FakePurifier,
) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.clock.advance(1.5)
    held.report()
    held.clock.advance(0.5)

    assert held.wants == [{"plasmawave": Plasmawave.ON}]


def test_a_stream_of_sensor_reports_does_not_hold_it_off(held: FakePurifier) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    for reading in range(10):
        held.clock.advance(0.5)
        held.report(air_quality=str(reading), pm25=reading)

    assert held.wants == [{"plasmawave": Plasmawave.ON}]


def test_a_report_that_changes_nothing_held_sends_nothing(held: FakePurifier) -> None:
    held.report(brightness="30", air_quality="02")
    held.quiet()

    assert held.wants == []


def test_leaves_the_fan_speed_to_the_purifier_in_auto(held: FakePurifier) -> None:
    held.report(airflow=Airflow.TURBO)
    held.quiet()
    held.report(airflow=Airflow.SLEEP)
    held.quiet()

    assert held.wants == []


def test_puts_the_fan_speed_back_in_manual(manual: FakePurifier) -> None:
    manual.report(airflow=Airflow.LOW)
    manual.quiet()

    assert manual.wants == [{"airflow": Airflow.HIGH}]


def test_puts_manual_back_when_the_purifier_is_switched_to_auto(manual: FakePurifier) -> None:
    manual.report(mode=Mode.AUTO, airflow=Airflow.LOW)
    manual.quiet()

    assert manual.wants == [TO_MANUAL]


def test_asks_for_everything_when_turned_off_since_an_off_purifier_reports_other_settings(
    held: FakePurifier,
) -> None:
    held.report(power=Power.OFF, plasmawave=Plasmawave.OFF)
    held.quiet()

    assert held.wants == [{"power": Power.ON, "mode": Mode.AUTO, "plasmawave": Plasmawave.ON}]


def test_only_turns_the_purifier_back_off_when_off_is_what_it_keeps(
    purifier: FakePurifier,
) -> None:
    purifier.state = dict(OFF)
    purifier.hold.turn_on()

    purifier.report(power=Power.ON, plasmawave=Plasmawave.ON, mode=Mode.MANUAL)
    purifier.quiet()
    assert purifier.wants == [{"power": Power.OFF}]


def test_does_not_act_while_the_purifier_cannot_be_reached_then_puts_the_change_back(
    held: FakePurifier,
) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.state = None
    held.quiet()
    assert held.wants == []
    assert held.store.state == {"held": AUTO}

    held.state = {**AUTO, "plasmawave": Plasmawave.OFF}
    held.hold.reported()
    held.quiet()
    assert held.wants == [{"plasmawave": Plasmawave.ON}]


def test_puts_back_a_second_change_after_the_first(held: FakePurifier) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.quiet()
    held.settle()

    held.report(power=Power.OFF)
    held.quiet()
    assert len(held.wants) == 2
    assert held.store.state == {"held": AUTO}


def test_reports_while_putting_settings_back_do_not_start_another_restore(
    held: FakePurifier,
) -> None:
    held.report(power=Power.OFF, plasmawave=Plasmawave.OFF)
    held.quiet()
    held.report(power=Power.ON)
    held.quiet()

    assert len(held.wants) == 1


def test_a_press_while_putting_settings_back_is_put_back_next(held: FakePurifier) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.quiet()
    held.report(mode=Mode.MANUAL)
    held.settle()

    held.quiet()
    assert held.wants == [{"plasmawave": Plasmawave.ON}, {"mode": Mode.AUTO}]
    assert held.store.state == {"held": AUTO}


# A change asked for through Home Assistant


def test_a_change_asked_for_is_kept_at_once(held: FakePurifier) -> None:
    held.ask(**TO_MANUAL)

    assert held.store.state == {"held": MANUAL}


def test_a_change_asked_for_is_not_put_back(held: FakePurifier) -> None:
    held.ask(**TO_MANUAL)
    held.report(mode=Mode.MANUAL)
    held.settle(TO_MANUAL)
    held.quiet()

    assert held.store.state == {"held": MANUAL}
    assert held.wants == []


def test_keeps_what_a_command_changed_on_its_own(held: FakePurifier) -> None:
    held.ask(power=Power.OFF)
    held.settle({"power": Power.OFF, "plasmawave": Plasmawave.OFF})
    held.quiet()

    assert held.store.state == {"held": OFF}
    assert held.wants == []


def test_asked_to_sleep_keeps_plasmawave_as_it_was(held: FakePurifier) -> None:
    to_sleep = {"mode": Mode.MANUAL, "airflow": Airflow.SLEEP}
    held.ask(**to_sleep)
    held.settle({**to_sleep, "plasmawave": Plasmawave.OFF})
    held.quiet()

    assert held.store.state == {"held": {**AUTO, **to_sleep}}
    assert held.wants == []


ASLEEP = {"airflow": Airflow.SLEEP, "plasmawave": Plasmawave.OFF}
AWAKE = {"airflow": Airflow.LOW, "plasmawave": Plasmawave.ON}


def test_auto_dropping_to_sleep_speed_in_the_dark_is_left_alone(held: FakePurifier) -> None:
    held.report(**ASLEEP)
    held.quiet()

    assert held.wants == []
    assert held.store.state == {"held": AUTO}


def test_waking_up_from_sleep_speed_is_left_alone(held: FakePurifier) -> None:
    held.report(**ASLEEP)
    held.quiet()
    held.report(**AWAKE)
    held.quiet()

    assert held.wants == []


def test_plasmawave_still_off_once_awake_is_put_back(held: FakePurifier) -> None:
    held.report(**ASLEEP)
    held.quiet()
    held.report(airflow=Airflow.LOW)
    held.quiet()

    assert held.wants == [{"plasmawave": Plasmawave.ON}]


def test_a_mode_press_at_sleep_speed_is_put_back(held: FakePurifier) -> None:
    held.report(**ASLEEP)
    held.quiet()
    held.report(mode=Mode.MANUAL)
    held.quiet()

    assert held.wants == [{"mode": Mode.AUTO}]


def test_turned_on_at_sleep_speed_takes_plasmawave_once_awake(purifier: FakePurifier) -> None:
    asleep = {"power": Power.ON, "mode": Mode.AUTO, "airflow": Airflow.SLEEP}
    purifier.state = {**asleep, "plasmawave": Plasmawave.OFF}
    purifier.hold.turn_on()
    assert purifier.store.state == {"held": asleep}

    purifier.report(**AWAKE)
    purifier.quiet()
    assert purifier.store.state == {"held": {**asleep, "plasmawave": Plasmawave.ON}}
    assert purifier.wants == []

    purifier.report(plasmawave=Plasmawave.OFF)
    purifier.quiet()
    assert purifier.wants == [{"plasmawave": Plasmawave.ON}]


def test_keeps_what_a_command_changed_on_its_own_when_reported_after_it_finished(
    purifier: FakePurifier,
) -> None:
    purifier.state = dict(OFF)
    purifier.hold.turn_on()

    purifier.ask(power=Power.ON)
    purifier.settle({"power": Power.ON})
    purifier.clock.advance(1)
    purifier.report(plasmawave=Plasmawave.ON)
    purifier.quiet()

    assert purifier.store.state == {"held": AUTO}
    assert purifier.wants == []


def test_a_press_is_still_put_back_when_a_command_was_for_a_setting_it_does_not_hold(
    held: FakePurifier,
) -> None:
    held.report(mode=Mode.MANUAL, airflow=Airflow.TURBO)
    held.ask(brightness="30")
    held.settle({})
    held.quiet()

    assert held.wants == [{"mode": Mode.AUTO}]
    assert held.store.state == {"held": AUTO}


def test_reads_the_other_settings_again_once_a_command_is_done(held: FakePurifier) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.ask(**TO_MANUAL)
    held.quiet()
    held.settle(TO_MANUAL)
    held.quiet()

    assert held.wants == []
    assert held.store.state == {"held": {**MANUAL, "plasmawave": Plasmawave.OFF}}


def test_a_change_asked_for_is_sent_again_when_the_purifier_went_offline_before_it_landed(
    held: FakePurifier,
) -> None:
    held.ask(**TO_MANUAL)
    held.state = None
    held.settle({})
    held.quiet()
    assert held.store.state == {"held": MANUAL}

    held.state = dict(AUTO)
    held.hold.reported()
    held.quiet()
    assert held.store.state == {"held": MANUAL}
    assert held.wants == [TO_MANUAL]


def test_a_change_asked_for_while_putting_settings_back_is_kept(
    held: FakePurifier, caplog: pytest.LogCaptureFixture
) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.quiet()
    held.ask(**TO_MANUAL)
    held.settle({**TO_MANUAL, "plasmawave": Plasmawave.ON})
    held.quiet()

    assert held.store.state == {"held": MANUAL}
    assert len(held.wants) == 1
    assert warnings(caplog) == []


def test_an_ask_while_off_is_ignored(purifier: FakePurifier) -> None:
    purifier.ask(mode=Mode.MANUAL)
    purifier.settle({"mode": Mode.MANUAL})
    purifier.quiet()

    assert purifier.store.state is None


# A restore that does not land


def test_a_restore_that_did_not_land_is_tried_again(
    held: FakePurifier, caplog: pytest.LogCaptureFixture
) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.quiet()
    held.settle({})
    held.quiet()
    held.settle()

    assert held.wants == [{"plasmawave": Plasmawave.ON}] * 2
    assert held.store.state == {"held": AUTO}
    assert warnings(caplog) == []


def test_keeps_trying_while_commands_fail_or_buttons_are_pressed_again(
    held: FakePurifier, caplog: pytest.LogCaptureFixture
) -> None:
    held.report(power=Power.OFF)
    for _ in range(SETTINGS.max_restores):
        held.quiet()
        held.settle({})

    assert len(held.wants) == SETTINGS.max_restores
    assert held.store.state == {"held": AUTO}
    assert warnings(caplog) == []


def test_keeps_what_the_purifier_reports_once_it_has_refused_a_setting_twice(
    held: FakePurifier, caplog: pytest.LogCaptureFixture
) -> None:
    held.report(plasmawave=Plasmawave.OFF)
    held.quiet()
    held.settle({}, refused=["plasmawave"])
    assert warnings(caplog) == []

    held.quiet()
    assert len(held.wants) == 2
    held.settle({}, refused=["plasmawave"])

    assert warnings(caplog) == [
        "Office: virtual child lock could not put back plasmawave, "
        "keeping what the purifier reports"
    ]
    assert held.store.state == {"held": {**AUTO, "plasmawave": Plasmawave.OFF}}
    held.quiet()
    assert len(held.wants) == 2


def test_keeps_holding_the_settings_the_purifier_did_take(held: FakePurifier) -> None:
    held.report(mode=Mode.MANUAL, plasmawave=Plasmawave.OFF)
    held.quiet()
    held.settle({"mode": Mode.AUTO}, refused=["plasmawave"])
    held.quiet()
    held.settle({}, refused=["plasmawave"])

    assert held.store.state == {"held": {**AUTO, "plasmawave": Plasmawave.OFF}}

    held.report(mode=Mode.MANUAL)
    held.quiet()
    assert held.wants[-1] == {"mode": Mode.AUTO}


def test_starts_counting_again_after_a_restore_the_purifier_took(
    held: FakePurifier, caplog: pytest.LogCaptureFixture
) -> None:
    for _ in range(3):
        held.report(plasmawave=Plasmawave.OFF)
        held.quiet()
        held.settle({}, refused=["plasmawave"])
        held.quiet()
        held.settle()
        held.clock.advance(SETTINGS.window)

    assert held.store.state == {"held": AUTO}
    assert warnings(caplog) == []


# Buttons pressed over and over


def press_and_restore(purifier: FakePurifier) -> None:
    purifier.report(plasmawave=Plasmawave.OFF)
    purifier.quiet()
    if purifier.busy():
        purifier.settle()


def test_rests_after_too_many_restores_then_puts_the_settings_back(
    held: FakePurifier, caplog: pytest.LogCaptureFixture
) -> None:
    for _ in range(SETTINGS.max_restores):
        press_and_restore(held)
    assert len(held.wants) == SETTINGS.max_restores

    press_and_restore(held)
    press_and_restore(held)
    assert len(held.wants) == SETTINGS.max_restores
    assert warnings(caplog) == [
        "Office: virtual child lock put settings back 3 times in a row, resting"
    ]
    assert held.store.state == {"held": AUTO}

    held.clock.advance(SETTINGS.window)
    assert len(held.wants) == SETTINGS.max_restores + 1


def test_restores_spread_over_time_never_rest(
    held: FakePurifier, caplog: pytest.LogCaptureFixture
) -> None:
    for _ in range(SETTINGS.max_restores * 3):
        press_and_restore(held)
        held.clock.advance(SETTINGS.window / 2)

    assert len(held.wants) == SETTINGS.max_restores * 3
    assert warnings(caplog) == []


def test_turning_off_and_on_ends_a_rest(held: FakePurifier) -> None:
    for _ in range(SETTINGS.max_restores + 1):
        press_and_restore(held)
    held.report(plasmawave=Plasmawave.ON)

    held.hold.turn_off()
    held.hold.turn_on()
    press_and_restore(held)

    assert len(held.wants) == SETTINGS.max_restores + 1


@pytest.mark.parametrize(
    ("held_settings", "current", "expected"),
    [
        pytest.param(AUTO, AUTO, {}, id="nothing changed"),
        pytest.param(AUTO, {**AUTO, "airflow": Airflow.TURBO}, {}, id="auto picks its speed"),
        pytest.param(AUTO, MANUAL, {"mode": Mode.AUTO}, id="auto to manual"),
        pytest.param(
            MANUAL,
            {**MANUAL, "airflow": Airflow.SLEEP},
            {"airflow": Airflow.HIGH},
            id="manual speed",
        ),
        pytest.param(MANUAL, AUTO, TO_MANUAL, id="manual to auto"),
        pytest.param(
            AUTO,
            {**AUTO, "plasmawave": Plasmawave.OFF},
            {"plasmawave": Plasmawave.ON},
            id="plasmawave",
        ),
        pytest.param(
            AUTO,
            OFF,
            {"power": Power.ON, "mode": Mode.AUTO, "plasmawave": Plasmawave.ON},
            id="turned off in auto",
        ),
        pytest.param(MANUAL, {**MANUAL, "power": Power.OFF}, MANUAL, id="turned off in manual"),
        pytest.param(OFF, OFF, {}, id="kept off"),
        pytest.param(OFF, MANUAL, {"power": Power.OFF}, id="turned on"),
        pytest.param(
            {"power": Power.ON, "mode": Mode.AUTO},
            {**AUTO, "plasmawave": Plasmawave.OFF},
            {},
            id="a purifier without plasmawave",
        ),
        pytest.param(
            AUTO,
            {**AUTO, "airflow": Airflow.SLEEP, "plasmawave": Plasmawave.OFF},
            {},
            id="auto at sleep speed",
        ),
        pytest.param(
            AUTO,
            {**AUTO, "mode": Mode.MANUAL, "airflow": Airflow.SLEEP, "plasmawave": Plasmawave.OFF},
            {"mode": Mode.AUTO},
            id="sleep pressed in auto",
        ),
        pytest.param(
            {**MANUAL, "airflow": Airflow.SLEEP},
            OFF,
            {"power": Power.ON, "mode": Mode.MANUAL, "airflow": Airflow.SLEEP},
            id="turned off while kept in sleep",
        ),
        pytest.param(
            {**MANUAL, "airflow": Airflow.SLEEP},
            {**MANUAL, "airflow": Airflow.LOW, "plasmawave": Plasmawave.OFF},
            {"airflow": Airflow.SLEEP},
            id="speed pressed while kept in sleep",
        ),
        pytest.param({}, AUTO, {}, id="nothing kept"),
    ],
)
def test_drift(
    held_settings: dict[str, Any], current: dict[str, Any], expected: dict[str, Any]
) -> None:
    assert drift(held_settings, current) == expected
