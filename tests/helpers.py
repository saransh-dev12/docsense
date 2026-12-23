"""Paths and loaders shared by the tests (fixtures live in conftest.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
DATASETS = ROOT / "evals" / "datasets"
TEST_ADMIN_TOKEN = "test-admin-token-0123456789abcdef"


def load_jsonl(name: str) -> list[dict[str, Any]]:
    path = DATASETS / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def manifest() -> list[dict[str, Any]]:
    return json.loads((SAMPLES / "manifest.json").read_text(encoding="utf-8"))
