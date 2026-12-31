"""The control loop on its own, against a purifier the test drives."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest

from custom_components.winix_purifiers.control_loop import (
    ControlLoop,
    ControlSettings,
    NotAppliedError,
)

SETTINGS = ControlSettings(start_delay=0.01, report_timeout=0.05, check_timeout=0.05)
REPORT_DELAY = 0.01


class FakePurifier:
    """Applies and reports each command unless told otherwise."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {
            "power": "1",
            "mode": "01",
            "airflow": "01",
            "plasmawave": "1",
        }
        self.sends: list[str] = []
        self.assumed: list[str] = []
        self.changes = 0
        self.checks = 0
        self.settles = 0
        self.refused: list[str] = []
        self.failed: bool | None = None
        self.busy_when_settled: list[bool] = []
        self.reports = True
        self.also: dict[str, dict[str, Any]] = {}
        self.error: Exception | None = None
        self.on_check: dict[str, Any] | None = None
        self.loop = ControlLoop(self, self, SETTINGS)

    def reported(self) -> dict[str, Any]:
        return self.state

    async def send(self, control: str, value: Any) -> None:
        self.sends.append(f"{control}={value}")
        if self.error:
            raise self.error
        if self.reports:
            report = {control: value, **self.also.get(control, {})}
            asyncio.get_running_loop().call_later(REPORT_DELAY, self.report, report)

    def assume(self, control: str, value: Any) -> None:
        self.assumed.append(f"{control}={value}")
        self.state[control] = value

    def changed(self) -> None:
        self.changes += 1

    def check(self) -> None:
        self.checks += 1
        if self.on_check is not None:
            asyncio.get_running_loop().call_later(REPORT_DELAY, self.report, self.on_check)

    def settled(self, refused: Sequence[str], failed: bool) -> None:
        self.settles += 1
        self.refused = list(refused)
        self.failed = failed
        self.busy_when_settled.append(self.loop.busy())

    def report(self, status: dict[str, Any]) -> None:
        self.state.update(status)
        self.loop.reported(status)


@pytest.fixture
def purifier() -> FakePurifier:
    return FakePurifier()


async def test_shows_what_was_asked_until_the_purifier_reports_it(purifier: FakePurifier) -> None:
    asked = asyncio.ensure_future(purifier.loop.want({"airflow": "03"}))
    await asyncio.sleep(0)
    assert purifier.loop.wanted() == {"airflow": "03"}

    await asked
    assert purifier.loop.wanted() == {}
    assert purifier.state["airflow"] == "03"


async def test_asks_that_arrive_together_become_one_set_of_commands(purifier: FakePurifier) -> None:
    purifier.state.update(power="0", plasmawave="0")

    await asyncio.gather(
        purifier.loop.want({"power": "1", "plasmawave": "1"}),
        purifier.loop.want({"power": "1", "mode": "02", "airflow": "02"}),
        purifier.loop.want({"power": "1", "mode": "02", "airflow": "03"}),
    )

    assert purifier.sends == ["power=1", "mode=02", "airflow=03", "plasmawave=1"]


async def test_sends_nothing_when_the_purifier_is_already_there(purifier: FakePurifier) -> None:
    await purifier.loop.want({"power": "1", "mode": "01"})

    assert purifier.sends == []
    assert purifier.checks == 0


async def test_a_later_ask_can_drop_an_earlier_one(purifier: FakePurifier) -> None:
    await asyncio.gather(
        purifier.loop.want({"mode": "02", "airflow": "03"}),
        purifier.loop.want({"mode": "01"}, drop=("airflow",)),
    )

    assert purifier.sends == []


async def test_waits_for_the_report_before_the_next_command(purifier: FakePurifier) -> None:
    asked = asyncio.ensure_future(purifier.loop.want({"mode": "02", "airflow": "03"}))
    await asyncio.sleep(SETTINGS.start_delay + REPORT_DELAY / 2)
    assert purifier.sends == ["mode=02"]

    await asked
    assert purifier.sends == ["mode=02", "airflow=03"]
    assert purifier.checks == 1


async def test_sends_back_what_a_command_changed_on_its_own(purifier: FakePurifier) -> None:
    purifier.state.update(power="0", plasmawave="0")
    purifier.also["power"] = {"plasmawave": "1"}

    await purifier.loop.want({"power": "1", "plasmawave": "0"})

    assert purifier.sends == ["power=1", "plasmawave=0"]


async def test_a_report_of_the_old_value_is_not_an_answer(purifier: FakePurifier) -> None:
    purifier.reports = False
    asked = asyncio.ensure_future(purifier.loop.want({"airflow": "03"}))
    await asyncio.sleep(SETTINGS.start_delay + REPORT_DELAY)
    purifier.report({"airflow": "01"})
    purifier.report({"airflow": "03"})

    await asked
    assert purifier.sends == ["airflow=03"]
    assert purifier.assumed == []


async def test_a_command_no_report_confirmed_is_sent_again_when_the_reading_disagrees(
    purifier: FakePurifier,
) -> None:
    purifier.reports = False
    asked = asyncio.ensure_future(purifier.loop.want({"airflow": "03"}))
    while not purifier.checks:
        await asyncio.sleep(0.001)
    purifier.reports = True
    purifier.report({"airflow": "01"})

    await asked
    assert purifier.sends == ["airflow=03", "airflow=03"]
    assert purifier.state["airflow"] == "03"


async def test_commands_are_taken_as_applied_when_no_reading_comes(purifier: FakePurifier) -> None:
    purifier.reports = False

    await purifier.loop.want({"mode": "02", "airflow": "03"})

    assert purifier.sends == ["mode=02", "airflow=03"]
    assert purifier.assumed == ["mode=02", "airflow=03"]
    assert purifier.loop.wanted() == {}


async def test_gives_up_and_raises_when_the_purifier_keeps_its_value(
    purifier: FakePurifier,
) -> None:
    purifier.reports = False
    purifier.on_check = {"airflow": "01"}

    with pytest.raises(NotAppliedError):
        await purifier.loop.want({"airflow": "03"})

    assert purifier.sends == ["airflow=03"] * SETTINGS.max_attempts
    assert purifier.loop.wanted() == {}
    assert purifier.state["airflow"] == "01"


async def test_giving_up_on_one_control_does_not_fail_an_ask_for_another(
    purifier: FakePurifier,
) -> None:
    purifier.reports = False
    purifier.on_check = {"airflow": "01", "plasmawave": "0"}

    speed, plasmawave = await asyncio.gather(
        purifier.loop.want({"airflow": "03"}),
        purifier.loop.want({"plasmawave": "0"}),
        return_exceptions=True,
    )

    assert isinstance(speed, NotAppliedError)
    assert plasmawave is None


async def test_a_rejected_command_fails_every_ask_and_keeps_what_already_went_out(
    purifier: FakePurifier,
) -> None:
    purifier.reports = False
    original_send = purifier.send

    async def send(control: str, value: Any) -> None:
        purifier.error = ValueError("rejected") if control == "airflow" else None
        await original_send(control, value)

    purifier.send = send  # type: ignore[method-assign]

    results = await asyncio.gather(
        purifier.loop.want({"mode": "02", "airflow": "03"}),
        purifier.loop.want({"plasmawave": "0"}),
        return_exceptions=True,
    )

    assert [type(result) for result in results] == [ValueError, ValueError]
    assert purifier.sends == ["mode=02", "airflow=03"]
    assert purifier.assumed == ["mode=02"]
    assert purifier.loop.wanted() == {}


async def test_works_again_after_a_rejected_command(purifier: FakePurifier) -> None:
    purifier.error = ValueError("rejected")
    with pytest.raises(ValueError, match="rejected"):
        await purifier.loop.want({"airflow": "03"})
    purifier.error = None

    await purifier.loop.want({"airflow": "05"})

    assert purifier.state["airflow"] == "05"


async def test_stop_cancels_whoever_is_waiting(purifier: FakePurifier) -> None:
    asked = asyncio.ensure_future(purifier.loop.want({"airflow": "03"}))
    await asyncio.sleep(0)
    purifier.loop.stop()

    with pytest.raises(asyncio.CancelledError):
        await asked
    assert purifier.sends == []


async def test_is_busy_from_the_ask_until_everything_is_out(purifier: FakePurifier) -> None:
    assert not purifier.loop.busy()

    asked = asyncio.ensure_future(purifier.loop.want({"mode": "02", "airflow": "03"}))
    await asyncio.sleep(0)
    assert purifier.loop.busy()
    assert purifier.settles == 0

    await asked
    await asyncio.sleep(0)
    assert not purifier.loop.busy()


async def test_settles_once_for_asks_that_arrive_together(purifier: FakePurifier) -> None:
    await asyncio.gather(
        purifier.loop.want({"mode": "02"}),
        purifier.loop.want({"airflow": "03"}),
        purifier.loop.want({"plasmawave": "0"}),
    )
    await asyncio.sleep(0)

    assert purifier.settles == 1
    assert purifier.busy_when_settled == [False]
    assert purifier.refused == []


async def test_settles_when_there_was_nothing_to_send(purifier: FakePurifier) -> None:
    await purifier.loop.want({"power": "1"})
    await asyncio.sleep(0)

    assert purifier.sends == []
    assert purifier.settles == 1


async def test_settles_after_giving_up_and_says_what_the_purifier_refused(
    purifier: FakePurifier,
) -> None:
    purifier.reports = False
    purifier.on_check = {"airflow": "01", "plasmawave": "0"}

    results = await asyncio.gather(
        purifier.loop.want({"airflow": "03"}),
        purifier.loop.want({"plasmawave": "0"}),
        return_exceptions=True,
    )
    await asyncio.sleep(0)

    assert isinstance(results[0], NotAppliedError)
    assert purifier.settles == 1
    assert purifier.busy_when_settled == [False]
    assert purifier.refused == ["airflow"]


async def test_what_was_refused_is_not_carried_into_the_next_run(purifier: FakePurifier) -> None:
    purifier.reports = False
    purifier.on_check = {"airflow": "01"}
    with pytest.raises(NotAppliedError):
        await purifier.loop.want({"airflow": "03"})
    await asyncio.sleep(0)
    purifier.reports = True
    purifier.on_check = None

    await purifier.loop.want({"plasmawave": "0"})
    await asyncio.sleep(0)

    assert purifier.settles == 2
    assert purifier.refused == []


async def test_settles_after_a_rejected_command(purifier: FakePurifier) -> None:
    purifier.error = ValueError("rejected")

    with pytest.raises(ValueError, match="rejected"):
        await purifier.loop.want({"airflow": "03"})
    await asyncio.sleep(0)

    assert purifier.settles == 1
    assert purifier.refused == []
    assert purifier.failed is True
    assert not purifier.loop.busy()


async def test_a_failure_is_not_carried_into_the_next_run(purifier: FakePurifier) -> None:
    purifier.error = ValueError("rejected")
    with pytest.raises(ValueError, match="rejected"):
        await purifier.loop.want({"airflow": "03"})
    await asyncio.sleep(0)
    purifier.error = None

    await purifier.loop.want({"plasmawave": "0"})
    await asyncio.sleep(0)

    assert purifier.settles == 2
    assert purifier.failed is False


async def test_does_not_settle_when_stopped(purifier: FakePurifier) -> None:
    purifier.reports = False
    asked = asyncio.ensure_future(purifier.loop.want({"airflow": "03"}))
    await asyncio.sleep(SETTINGS.start_delay + REPORT_DELAY / 2)
    purifier.loop.stop()

    with pytest.raises(asyncio.CancelledError):
        await asked
    await asyncio.sleep(0)
    assert purifier.settles == 0
