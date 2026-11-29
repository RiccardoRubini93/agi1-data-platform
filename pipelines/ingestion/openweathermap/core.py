"""Logic shared by the CLI and the Cloud Function: cities x endpoint -> NDJSON rows."""

from __future__ import annotations

import csv
import json
import logging
from datetime import datetime
from pathlib import Path

try:  # imported as part of the package (CLI, tests)
    from .client import OwmError
except ImportError:  # imported top-level (Cloud Function, package folder as source root)
    from client import OwmError

CITIES_CSV = Path(__file__).with_name("cities.csv")
THELOOK_CSV = Path(__file__).with_name("thelook_cities.csv")
ENDPOINTS = ("current", "forecast")
# Extra fields written only for the TheLook cities (the Italian rows stay unchanged).
THELOOK_FIELDS = ("thelook_country", "thelook_city", "timezone")

log = logging.getLogger("openweathermap")


def _read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_cities(paths: tuple[Path, ...] = (CITIES_CSV, THELOOK_CSV)) -> list[dict]:
    """Union of the seed files, in order. A duplicated city_id is an error."""
    cities: list[dict] = []
    seen: set[str] = set()
    for path in paths:
        for city in _read_csv(path):
            if city["city_id"] in seen:
                raise ValueError(f"duplicate city_id: {city['city_id']}")
            seen.add(city["city_id"])
            cities.append(city)
    return cities


def object_path(endpoint: str, ingested_at: datetime, run_id: str) -> str:
    """Landing layout, read by the BigQuery external tables: do not change."""
    return (
        f"openweathermap/{endpoint}/dt={ingested_at:%Y-%m-%d}/"
        f"hour={ingested_at:%H}/run-{run_id}.ndjson"
    )


def collect_rows(
    client, endpoint: str, cities: list[dict], run_id: str, ingested_at: datetime
) -> tuple[list[str], list[str]]:
    """Fetch `endpoint` for every city. Returns (NDJSON rows, failed city_ids)."""
    fetch = client.fetch_current if endpoint == "current" else client.fetch_forecast
    rows: list[str] = []
    failed: list[str] = []
    for city in cities:
        try:
            payload = fetch(float(city["lat"]), float(city["lon"]))
        except OwmError as exc:
            log.error("city %s failed: %s", city["city_id"], exc)
            failed.append(city["city_id"])
            continue
        row = {
            "city_id": city["city_id"],
            "endpoint": endpoint,
            "ingested_at": ingested_at.isoformat(),
            "run_id": run_id,
            "payload": payload,
        }
        row.update({k: city[k] for k in THELOOK_FIELDS if city.get(k)})
        rows.append(json.dumps(row, ensure_ascii=False))
    return rows, failed
