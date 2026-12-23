"""Ingest the labelled sample corpus (samples/manifest.json) through the production pipeline."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from docsense.config import Settings
from docsense.db import session_scope
from docsense.ingest.parsing import UploadRejected
from docsense.llm.gateway import LLMGateway
from docsense.services.ingest import IngestOutcome, ingest_document


class SeedError(Exception):
    pass


@dataclass
class SeedReport:
    outcomes: dict[str, IngestOutcome] = field(default_factory=dict)  # manifest file -> outcome
    rejected: dict[str, str] = field(default_factory=dict)  # manifest file -> reason

    @property
    def created(self) -> int:
        return sum(1 for outcome in self.outcomes.values() if not outcome.deduplicated)

    @property
    def deduplicated(self) -> int:
        return sum(1 for outcome in self.outcomes.values() if outcome.deduplicated)


def seed_manifest(samples: Path, gateway: LLMGateway, settings: Settings) -> SeedReport:
    manifest_path = samples / "manifest.json"
    if not manifest_path.is_file():
        raise SeedError(f"no manifest at {manifest_path}; run scripts/generate_samples.py first")
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = SeedReport()
    for entry in entries:
        path = samples / entry["file"]
        with session_scope() as session:
            try:
                outcome = ingest_document(
                    session,
                    gateway,
                    settings,
                    data=path.read_bytes(),
                    filename=path.name,
                    title=entry["title"],
                    is_synthetic=bool(entry.get("is_synthetic", False)),
                )
            except UploadRejected as exc:
                report.rejected[entry["file"]] = exc.message
                continue
        report.outcomes[entry["file"]] = outcome
    return report
