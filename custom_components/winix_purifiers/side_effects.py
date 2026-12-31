"""What a purifier changes on its own after a command, observed from device testing."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import Airflow, Mode, Plasmawave, Power


class SideEffects:
    def __init__(self) -> None:
        # PlasmaWave as last seen running at a speed other than sleep. The purifier turns it
        # off for sleep and returns to this when it leaves sleep.
        self._awake_plasmawave: Any = None

    def seen(self, settings: Mapping[str, Any]) -> None:
        """Call with the purifier's settings whenever they change."""
        if settings.get("power") == Power.ON and settings.get("airflow") != Airflow.SLEEP:
            self._awake_plasmawave = settings.get("plasmawave")

    def of(self, control: str, value: Any, settings: Mapping[str, Any]) -> dict[str, Any]:
        """What else changes when the purifier, now at settings, takes this command."""
        if control == "power":
            if value == Power.OFF:
                return {"mode": Mode.AUTO, "plasmawave": Plasmawave.OFF}
            return {"plasmawave": Plasmawave.ON}
        if control == "mode" and value == Mode.AUTO:
            return {"airflow": Airflow.LOW, **self._waking(settings)}
        if control == "airflow" and value == Airflow.SLEEP:
            return {"plasmawave": Plasmawave.OFF}
        if control == "airflow":
            return self._waking(settings)
        return {}

    def _waking(self, settings: Mapping[str, Any]) -> dict[str, Any]:
        if settings.get("airflow") != Airflow.SLEEP or self._awake_plasmawave is None:
            return {}
        return {"plasmawave": self._awake_plasmawave}
