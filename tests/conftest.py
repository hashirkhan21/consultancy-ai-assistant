import json
from pathlib import Path

import pytest

from consult_ai.config import load_profile

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def profile():
    return load_profile(ROOT / "config" / "consultant.example.json")


@pytest.fixture
def form():
    return json.loads((ROOT / "samples" / "intake-form.json").read_text())


@pytest.fixture
def notes():
    return (ROOT / "samples" / "meeting-notes.md").read_text()


class FakeProvider:
    """Returns canned JSON, or raises, so the model path is tested offline."""

    name = "fake"

    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def complete_json(self, system, user, schema):
        self.calls.append({"system": system, "user": user, "schema": schema})
        if self.error:
            raise self.error
        return self.reply


@pytest.fixture
def fake():
    return FakeProvider
