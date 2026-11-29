"""CLI: fetch OpenWeatherMap data for a list of cities and write NDJSON files."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .client import OwmClient
from .core import CITIES_CSV, collect_rows, load_cities, object_path  # noqa: F401

API_KEY_ENV = "OWM_API_KEY"

log = logging.getLogger("openweathermap")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m pipelines.ingestion.openweathermap",
        description="Fetch OpenWeatherMap data and write NDJSON files.",
    )
    parser.add_argument("--endpoint", required=True, choices=["current", "forecast"])
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--cities", help="comma-separated city_id list (default: all)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = _parse_args(argv)

    api_key = os.environ.get(API_KEY_ENV)
    if not api_key:
        print(f"error: environment variable {API_KEY_ENV} is not set", file=sys.stderr)
        return 2

    cities = load_cities()
    if args.cities:
        wanted = [c.strip() for c in args.cities.split(",") if c.strip()]
        unknown = sorted(set(wanted) - {c["city_id"] for c in cities})
        if unknown:
            print(f"error: unknown city_id: {', '.join(unknown)}", file=sys.stderr)
            return 2
        cities = [c for c in cities if c["city_id"] in wanted]

    client = OwmClient(api_key)
    run_id = uuid.uuid4().hex
    ingested_at = _utcnow()  # one timestamp per run: it also drives the partition path

    rows, failed = collect_rows(client, args.endpoint, cities, run_id, ingested_at)

    if rows:
        out = args.out_dir / object_path(args.endpoint, ingested_at, run_id)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(rows) + "\n", encoding="utf-8")
        log.info("wrote %s", out)

    log.info("run %s done: ok=%d ko=%d", run_id, len(rows), len(failed))
    return 1 if failed else 0
