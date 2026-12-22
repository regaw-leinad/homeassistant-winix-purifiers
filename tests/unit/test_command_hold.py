"""Reports that predate a command must not undo it."""

from __future__ import annotations

from freezegun.api import FrozenDateTimeFactory

from custom_components.winix_purifiers.command_hold import CommandHold


def test_passes_reports_through_when_nothing_is_held() -> None:
    hold = CommandHold(2.5)

    assert hold.accept({"mode": "manual", "airflow": "low"}) == {"mode": "manual", "airflow": "low"}


def test_drops_values_that_contradict_a_fresh_command() -> None:
    hold = CommandHold(2.5)
    hold.hold({"airflow": "high"})

    assert hold.accept({"mode": "manual", "airflow": "low"}) == {"mode": "manual"}


def test_releases_once_the_purifier_confirms() -> None:
    hold = CommandHold(2.5)
    hold.hold({"airflow": "high"})

    assert hold.accept({"airflow": "high"}) == {"airflow": "high"}
    assert hold.accept({"airflow": "low"}) == {"airflow": "low"}


def test_releases_after_the_settle_time(freezer: FrozenDateTimeFactory) -> None:
    hold = CommandHold(2.5)
    hold.hold({"airflow": "high"})

    freezer.tick(2.4)
    assert hold.accept({"airflow": "low"}) == {}
    freezer.tick(0.2)
    assert hold.accept({"airflow": "low"}) == {"airflow": "low"}


def test_a_report_without_the_held_value_keeps_the_hold() -> None:
    hold = CommandHold(2.5)
    hold.hold({"airflow": "high"})

    assert hold.accept({"air_quality": "good"}) == {"air_quality": "good"}
    assert hold.accept({"airflow": "low"}) == {}
