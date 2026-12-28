"""The sample data every feature is tried on: real texts and caption times, invented records."""
from __future__ import annotations

import json
from pathlib import Path

FILE = Path(__file__).with_name("sample.json")


def load() -> dict:
    return json.loads(FILE.read_text("utf-8"))


def empty() -> dict:
    """The first day: nothing has been made yet."""
    d = load()
    return {**d, "editions": [], "stories": [], "deliveries": [], "costs": {**d["costs"], "editions": {}}}
