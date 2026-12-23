"""Rule-based document classification. Only uncertain documents are sent to the model."""

from __future__ import annotations

import re
from dataclasses import dataclass

_RULES: dict[str, tuple[tuple[re.Pattern[str], int], ...]] = {
    "invoice": (
        (re.compile(r"(?i)\binvoice\s*(?:no\b|number\b|#)"), 3),
        (re.compile(r"(?i)\bamount due\b|\bbalance due\b"), 2),
        (re.compile(r"(?i)\bbill to\b"), 2),
        (re.compile(r"(?i)^\s*subtotal\b", re.MULTILINE), 2),
        (re.compile(r"(?i)\bdue date\b"), 2),
    ),
    "menu": (
        (re.compile(r"(?i)\bmenu\b"), 3),
        (re.compile(r"(?i)\b(?:starters?|appetizers?|mains?|desserts?|drinks?)\b"), 2),
        (re.compile(r"(?i)\ballergens?\b"), 2),
        (re.compile(r"(?i)\bserved with\b"), 1),
    ),
    "policy": (
        (re.compile(r"(?i)\bpolicy\b"), 3),
        (re.compile(r"(?i)\beffective date\b"), 2),
        (re.compile(r"(?i)\b(?:employees?|staff)\s+(?:must|shall)\b"), 2),
        (re.compile(r"(?i)\bapproval\b"), 1),
    ),
    "sop": (
        (re.compile(r"(?i)\bstandard operating procedure\b"), 4),
        (re.compile(r"(?i)\bsop\b"), 3),
        (re.compile(r"(?i)\bstep\s+\d+\b"), 2),
        (re.compile(r"(?i)\bprocedure\b"), 1),
        (re.compile(r"(?i)\bchecklist\b"), 1),
    ),
}

# A document is classified by rules only when the best type clearly wins.
MIN_SCORE = 4
MIN_MARGIN = 2


@dataclass(frozen=True)
class RuleClassification:
    doc_type: str | None  # None when the rules are not confident
    confidence: float
    scores: dict[str, int]


def classify_by_rules(text: str) -> RuleClassification:
    scores: dict[str, int] = {}
    for doc_type, rules in _RULES.items():
        # Repeats of one keyword count at most three times, so long documents do not win on volume.
        scores[doc_type] = sum(
            weight * min(len(pattern.findall(text)), 3) for pattern, weight in rules
        )
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    best_type, best = ranked[0]
    runner_up = ranked[1][1]
    if best >= MIN_SCORE and best - runner_up >= MIN_MARGIN:
        confidence = min(0.95, 0.6 + 0.05 * (best - runner_up))
        return RuleClassification(
            doc_type=best_type, confidence=round(confidence, 2), scores=scores
        )
    return RuleClassification(doc_type=None, confidence=0.0, scores=scores)
