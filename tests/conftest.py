import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from netproof.model import load_intent  # noqa: E402


@pytest.fixture
def intent():
    return load_intent(ROOT / "intent" / "intent.yaml")


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr("netproof.checks.time.sleep", lambda s: None)


def pytest_collection_modifyitems(config, items):
    if os.environ.get("NETPROOF_LAB") == "containerlab":
        return
    skip = pytest.mark.skip(reason="live twin tests need NETPROOF_LAB=containerlab")
    for item in items:
        if "lab" in item.keywords:
            item.add_marker(skip)
