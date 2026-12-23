"""Ingest the knowledge base into Qdrant (one collection per agent domain).

Usage:
    uv run python scripts/ingest.py                 # all domains
    uv run python scripts/ingest.py -d docker -d java
    uv run python scripts/ingest.py --recreate      # drop & rebuild collections
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.observability.logging import configure_logging, get_logger  # noqa: E402
from app.services import build_services  # noqa: E402


async def run(domains: list[str] | None, recreate: bool, data_dir: Path | None) -> int:
    settings = get_settings()
    if data_dir:
        settings.data_dir = data_dir
    configure_logging(settings)
    log = get_logger("ingest")
    services = build_services(settings, load_reranker=False)
    try:
        names = services.registry.names()
        selected = domains or names
        unknown = [d for d in selected if d not in names]
        if unknown:
            log.error("unknown_domains", unknown=unknown, known=names)
            return 2
        stats = await services.ingestion.ingest_all(selected, recreate=recreate)
        summary = [s.__dict__ for s in stats]
        print(json.dumps(summary, indent=2, default=str))
        return 1 if any(s.failed_files for s in stats) else 0
    finally:
        await services.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-d", "--domain", action="append", help="domain(s) to ingest")
    parser.add_argument("--recreate", action="store_true", help="drop and recreate collections")
    parser.add_argument("--data-dir", type=Path, default=None, help="override DATA_DIR")
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.domain, args.recreate, args.data_dir)))


if __name__ == "__main__":
    main()
