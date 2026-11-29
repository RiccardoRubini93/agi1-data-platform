"""Cloud Function entry point: fetch OpenWeatherMap data and write NDJSON to GCS.

Configuration comes only from environment variables:
  LANDING_BUCKET  name of the landing bucket (no gs:// prefix)
  OWM_API_KEY     OpenWeatherMap key (injected from Secret Manager)
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import functions_framework

try:  # package folder used as source root: top-level imports
    from client import OwmClient
    from core import ENDPOINTS, collect_rows, load_cities, object_path
except ImportError:  # imported as part of the package
    from .client import OwmClient
    from .core import ENDPOINTS, collect_rows, load_cities, object_path

log = logging.getLogger("openweathermap")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


FORECAST_LOCAL_HOUR = 6  # Europe/Rome: the forecast is fetched once a day, at 06:xx
LOCAL_TZ = ZoneInfo("Europe/Rome")


def _select_endpoints(request, now: datetime) -> tuple[str, ...] | None:
    """Endpoints to run: ?endpoints=a,b forces them, else current (+ forecast at 06 Rome).

    Returns None when the parameter holds an unknown endpoint.
    """
    args = getattr(request, "args", None)
    raw = args.get("endpoints") if args else None
    if raw:
        wanted = [e.strip() for e in raw.split(",") if e.strip()]
        if not wanted or any(e not in ENDPOINTS for e in wanted):
            return None
        return tuple(e for e in ENDPOINTS if e in wanted)
    if now.astimezone(LOCAL_TZ).hour == FORECAST_LOCAL_HOUR:
        return ENDPOINTS
    return ("current",)


def _storage_client():
    from google.cloud import storage

    return storage.Client()


def _upload(bucket_name: str, path: str, rows: list[str]) -> None:
    blob = _storage_client().bucket(bucket_name).blob(path)
    # if_generation_match=0: create only, never overwrite (objectCreator is enough).
    blob.upload_from_string(
        "\n".join(rows) + "\n",
        content_type="application/x-ndjson",
        if_generation_match=0,
    )


@functions_framework.http
def owm_ingest(request):
    bucket = os.environ.get("LANDING_BUCKET")
    api_key = os.environ.get("OWM_API_KEY")
    missing = [n for n, v in (("LANDING_BUCKET", bucket), ("OWM_API_KEY", api_key)) if not v]
    if missing:
        return {"error": f"missing environment variables: {', '.join(missing)}"}, 500

    ingested_at = _utcnow()  # one timestamp per run: it also drives the partition path
    endpoints = _select_endpoints(request, ingested_at)
    if endpoints is None:
        return {"error": f"invalid endpoints parameter, allowed: {', '.join(ENDPOINTS)}"}, 400

    client = OwmClient(api_key)
    cities = load_cities()
    run_id = uuid.uuid4().hex

    results: dict[str, dict] = {}
    all_ok = True
    for endpoint in endpoints:
        rows, failed = collect_rows(client, endpoint, cities, run_id, ingested_at)
        result = {"ok": len(rows), "ko": len(failed)}
        if failed:
            all_ok = False
        if rows:
            path = object_path(endpoint, ingested_at, run_id)
            try:
                _upload(bucket, path, rows)
                log.info("wrote gs://%s/%s", bucket, path)
            except Exception as exc:  # log the class only: keep messages free of values
                log.error("upload of %s failed: %s", endpoint, type(exc).__name__)
                result = {"ok": 0, "ko": len(cities), "upload_error": type(exc).__name__}
                all_ok = False
        results[endpoint] = result
        log.info("endpoint %s run %s: ok=%d ko=%d", endpoint, run_id, result["ok"], result["ko"])

    return {"run_id": run_id, "endpoints": results}, 200 if all_ok else 500
