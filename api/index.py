"""Vercel Python entrypoint. Vercel detects the `app` object; the src/ layout is added to the path
so the function works whether or not the project itself is installed into the environment."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from docsense.main import app

__all__ = ["app"]
