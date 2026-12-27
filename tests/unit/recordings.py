"""Messages recorded from real purifiers, replayed at the pace they arrived."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant

from .conftest import advance
from .fake_live import FakeLive

RECORDINGS = Path(__file__).parent.parent / "fixtures" / "recordings"

Message = dict[str, Any]


def recording(name: str) -> list[Message]:
    lines = (RECORDINGS / f"{name}.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def through_disconnect(messages: list[Message]) -> tuple[list[Message], list[Message]]:
    cut = next(i for i, m in enumerate(messages) if "/disconnected/" in m["topic"]) + 1
    return messages[:cut], messages[cut:]


async def replay(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    live: FakeLive,
    messages: list[Message],
    after: int = 0,
) -> int:
    """Publish each message after the gap it was recorded with, and return the last time."""
    at = after
    for message in messages:
        await advance(hass, freezer, (message["at"] - at) / 1000)
        at = message["at"]
        live.publish(message["topic"], message["payload"])
        await hass.async_block_till_done()
    return at
