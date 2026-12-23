"""Command line: seed the sample corpus, reset application data, show effective configuration.

python -m docsense.cli seed --samples samples
python -m docsense.cli reset-data --yes
python -m docsense.cli config
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from docsense.config import get_settings
from docsense.db import get_engine, session_scope
from docsense.services.maintenance import truncate_application_data
from docsense.services.runtime import get_gateway
from docsense.services.seeding import SeedError, seed_manifest


def seed(samples: Path) -> int:
    settings = get_settings()
    try:
        report = seed_manifest(samples, get_gateway(), settings)
    except SeedError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    for file, outcome in report.outcomes.items():
        print(
            f"{file}: doc {outcome.document_id} type={outcome.doc_type} "
            f"review={outcome.review_reasons or 'none'}"
        )
    for file, reason in report.rejected.items():
        print(f"rejected {file}: {reason}", file=sys.stderr)
    print(
        json.dumps(
            {
                "created": report.created,
                "deduplicated": report.deduplicated,
                "rejected": len(report.rejected),
            }
        )
    )
    return 1 if report.rejected else 0


def reset_data() -> None:
    with session_scope() as session:
        truncate_application_data(session)


def show_config() -> None:
    settings = get_settings()
    safe = settings.model_dump(exclude={"database_url", "openrouter_api_key", "admin_token"})
    safe["database_url"] = get_engine().url.render_as_string(hide_password=True)
    safe["openrouter_api_key_set"] = bool(settings.openrouter_api_key)
    safe["admin_token_set"] = settings.admin_enabled
    print(json.dumps(safe, indent=2, sort_keys=True, default=str))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="docsense")
    sub = parser.add_subparsers(dest="command", required=True)
    seed_cmd = sub.add_parser("seed", help="ingest the synthetic sample corpus")
    seed_cmd.add_argument("--samples", type=Path, default=Path("samples"))
    reset_cmd = sub.add_parser(
        "reset-data", help="delete all documents, invoices, reviews and traces"
    )
    reset_cmd.add_argument("--yes", action="store_true", help="confirm the deletion")
    sub.add_parser("config", help="print effective configuration without secrets")
    args = parser.parse_args(argv)

    if args.command == "seed":
        return seed(args.samples)
    if args.command == "reset-data":
        if not args.yes:
            print("refusing to delete application data without --yes", file=sys.stderr)
            return 2
        reset_data()
        print("application data deleted")
        return 0
    show_config()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
