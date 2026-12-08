#!/usr/bin/env python3
"""Ingest trusted reference documents into the TrustMatrix knowledge base (Phase 9).

This is the only ingestion path: there is deliberately no public ingestion API endpoint.
Sources are read only from the dedicated knowledge-source directory (default
`backend/data/knowledge/sources/`, override with KNOWLEDGE_SOURCE_DIR or --source-dir). The
directory may not overlap scan-upload storage, so user scan documents are never ingested.

Usage (from the project root):
    PYTHONPATH=backend ./backend/.venv/bin/python backend/scripts/ingest_knowledge.py            # ingest all
    PYTHONPATH=backend ./backend/.venv/bin/python backend/scripts/ingest_knowledge.py --file guides/ela.md
    PYTHONPATH=backend ./backend/.venv/bin/python backend/scripts/ingest_knowledge.py --list
    PYTHONPATH=backend ./backend/.venv/bin/python backend/scripts/ingest_knowledge.py --remove <source_id>
"""

import argparse
import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.database import close_mongodb_connection, connect_to_mongodb  # noqa: E402
from app.services.knowledge import (  # noqa: E402
    KnowledgeIngestionError,
    KnowledgeSourceError,
    ingest_knowledge_directory,
    ingest_knowledge_source,
    list_knowledge_sources,
    remove_knowledge_source,
    resolve_knowledge_source_dir,
)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="TrustMatrix AI knowledge-base ingestion (CLI only).")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--file", action="append", metavar="RELATIVE_PATH",
                        help="Ingest one file (path relative to the knowledge-source directory). Repeatable.")
    action.add_argument("--list", action="store_true", help="List ingested knowledge sources.")
    action.add_argument("--remove", metavar="SOURCE_ID", help="Remove a knowledge source and its chunks.")
    parser.add_argument("--source-dir", type=Path, default=None,
                        help="Override the knowledge-source directory (must not overlap scan storage).")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    settings = get_settings()
    db = connect_to_mongodb()
    try:
        if db.name != "trustmatrix":
            print("Refusing to run: knowledge base is restricted to the 'trustmatrix' database.", file=sys.stderr)
            return 2

        if args.list:
            output: object = list_knowledge_sources(db)
        elif args.remove:
            output = {"source_id": args.remove, "removed": remove_knowledge_source(db, args.remove)}
        else:
            source_dir = resolve_knowledge_source_dir(settings, args.source_dir)
            source_dir.mkdir(parents=True, exist_ok=True)
            if args.file:
                results = []
                for rel in args.file:
                    try:
                        results.append(ingest_knowledge_source(db, rel, settings=settings, source_dir=source_dir))
                    except (KnowledgeSourceError, KnowledgeIngestionError) as exc:
                        results.append({"status": "failed", "relative_path": rel, "error": str(exc)})
                output = {"results": results}
            else:
                output = ingest_knowledge_directory(db, settings=settings, source_dir=source_dir)

        print(json.dumps(output, ensure_ascii=False, indent=2, default=str))
        results = output.get("results", []) if isinstance(output, dict) else []
        return 1 if any(r.get("status") == "failed" for r in results) else 0
    except KnowledgeSourceError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    finally:
        close_mongodb_connection()


if __name__ == "__main__":
    raise SystemExit(main())
