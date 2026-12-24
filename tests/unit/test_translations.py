"""Every translation carries the same strings and placeholders as English."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

TRANSLATIONS = Path(__file__).parents[2] / "custom_components" / "winix_purifiers" / "translations"
PLACEHOLDER = re.compile(r"\{[a-z_]+\}")


def _flatten(node: dict, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten(value, path))
            continue
        flat[path] = value
    return flat


def _load(language: str) -> dict[str, str]:
    return _flatten(json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8")))


ENGLISH = _load("en")
LANGUAGES = sorted(path.stem for path in TRANSLATIONS.glob("*.json") if path.stem != "en")


def test_there_are_translations() -> None:
    assert LANGUAGES


@pytest.mark.parametrize("language", LANGUAGES)
def test_same_strings_as_english(language: str) -> None:
    assert _load(language).keys() == ENGLISH.keys()


@pytest.mark.parametrize("language", LANGUAGES)
def test_same_placeholders_as_english(language: str) -> None:
    translated = _load(language)
    for path, text in ENGLISH.items():
        assert sorted(PLACEHOLDER.findall(translated[path])) == sorted(
            PLACEHOLDER.findall(text)
        ), path
