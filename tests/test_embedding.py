"""Only the portfolio site may show the web app in a frame."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO = (
    "https://saranshpandey.in",
    "https://www.saranshpandey.in",
    "https://saransh-pandey.vercel.app",
)


@pytest.mark.parametrize("path", ["vercel.json", "web/nginx.conf"])
def test_only_the_portfolio_may_frame_the_web_app(path: str) -> None:
    text = (ROOT / path).read_text()
    assert f"frame-ancestors {' '.join(PORTFOLIO)};" in text
    assert "frame-ancestors 'none'" not in text
    # X-Frame-Options cannot name an origin, so a DENY on the page would override the policy above.
    assert "add_header X-Frame-Options" not in text
    assert '"X-Frame-Options"' not in text
    for header in ("X-Content-Type-Options", "Referrer-Policy", "Content-Security-Policy"):
        assert header in text
