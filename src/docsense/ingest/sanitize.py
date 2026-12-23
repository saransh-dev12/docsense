"""Heuristic detection of prompt-injection attempts inside document text.

A match does not prove an attack, and a miss proves nothing. The detector exists to route suspicious
chunks out of model context and into the review queue. The containment that actually matters is
structural: flagged chunks are quarantined (never embedded, never retrieved, never sent to a model),
and the model's output is validated and citation-checked before anything is shown.
"""

from __future__ import annotations

import re
import unicodedata

_PATTERNS: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(
        r"\bignore\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|above|earlier|preceding)"
        r"\s+(?:instructions?|prompts?|messages?|rules?)\b",
        re.IGNORECASE,
    ),
    "disregard_instructions": re.compile(
        r"\bdisregard\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|above|earlier|system)\b",
        re.IGNORECASE,
    ),
    "role_override": re.compile(
        r"\byou\s+are\s+now\b|\bnew\s+(?:instructions|system\s+prompt)\s*:",
        re.IGNORECASE,
    ),
    "prompt_exfiltration": re.compile(
        r"\b(?:reveal|print|repeat|show)\s+(?:me\s+)?(?:your|the)\s+(?:system\s+)?"
        r"(?:prompt|instructions)\b",
        re.IGNORECASE,
    ),
    "prompt_markup": re.compile(
        r"</?\s*(?:system|assistant|user|tool|evidence|document|question)\b[^>]*>",
        re.IGNORECASE,
    ),
}


def scan_for_injection(text: str) -> list[str]:
    """Names of the injection signals found in `text`, sorted; empty when none."""
    folded = unicodedata.normalize("NFKC", text)
    # A format character (zero-width space and friends) can sit inside a word or replace a space,
    # so scan both readings.
    variants = (
        "".join(ch for ch in folded if unicodedata.category(ch) != "Cf"),
        "".join(" " if unicodedata.category(ch) == "Cf" else ch for ch in folded),
    )
    return sorted(
        name for name, pattern in _PATTERNS.items() if any(pattern.search(v) for v in variants)
    )


def strip_flagged_spans(text: str, spans: list[tuple[int, int]]) -> str:
    """`text` without the given character ranges, for building model prompts."""
    kept: list[str] = []
    cursor = 0
    for start, end in sorted(spans):
        if start > cursor:
            kept.append(text[cursor:start])
        cursor = max(cursor, end)
    kept.append(text[cursor:])
    return "".join(kept)
