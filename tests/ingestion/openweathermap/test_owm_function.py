import csv
import importlib.util
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import responses

from pipelines.ingestion.openweathermap import main as fn_main

from conftest import CURRENT_URL, FAKE_KEY, FORECAST_URL, current_payload, forecast_payload

FIXED_NOW = datetime(2026, 3, 5, 7, 30, 15, tzinfo=timezone.utc)
BUCKET = "test-landing-bucket"
PKG_DIR = Path(fn_main.__file__).parent


def _seed_count(name):
    with open(PKG_DIR / name, encoding="utf-8", newline="") as f:
        return len(list(csv.DictReader(f)))


N_ITALIAN = _seed_count("cities.csv")
N_THELOOK = _seed_count("thelook_cities.csv")
N_CITIES = N_ITALIAN + N_THELOOK


class FakeRequest:
    def __init__(self, **args):
        self.args = args


BOTH = FakeRequest(endpoints="current,forecast")


class FakeBlob:
    def __init__(self, store, name):
        self._store, self._name = store, name

    def upload_from_string(self, data, content_type=None, **kwargs):
        self._store.append(
            {"name": self._name, "data": data, "content_type": content_type, **kwargs}
        )


class FakeStorage:
    def __init__(self):
        self.uploads = []
        self.buckets = []

    def bucket(self, name):
        self.buckets.append(name)
        return FakeBucket(self.uploads, name_path := name) if False else _Bucket(self, name)


class _Bucket:
    def __init__(self, storage, name):
        self._storage, self.name = storage, name

    def blob(self, path):
        return FakeBlob(self._storage.uploads, path)


@pytest.fixture
def storage(monkeypatch):
    fake = FakeStorage()
    monkeypatch.setattr(fn_main, "_storage_client", lambda: fake)
    monkeypatch.setattr(fn_main, "_utcnow", lambda: FIXED_NOW)
    return fake


@pytest.fixture
def env(monkeypatch, api_key):
    monkeypatch.setenv("LANDING_BUCKET", BUCKET)


def _mock_owm(current_status=200, forecast_status=200):
    responses.add(responses.GET, CURRENT_URL, json=current_payload(), status=current_status)
    responses.add(responses.GET, FORECAST_URL, json=forecast_payload(), status=forecast_status)


@responses.activate
def test_success_writes_one_object_per_endpoint(storage, env, caplog):
    caplog.set_level(logging.DEBUG)
    _mock_owm()
    body, status = fn_main.owm_ingest(BOTH)

    assert status == 200
    assert body["endpoints"] == {
        "current": {"ok": N_CITIES, "ko": 0},
        "forecast": {"ok": N_CITIES, "ko": 0},
    }
    assert storage.buckets == [BUCKET, BUCKET]
    assert len(storage.uploads) == 2
    run_id = body["run_id"]
    for up, endpoint in zip(storage.uploads, ("current", "forecast")):
        assert up["name"] == (
            f"openweathermap/{endpoint}/dt=2026-03-05/hour=07/run-{run_id}.ndjson"
        )
        assert up["if_generation_match"] == 0
        rows = [json.loads(line) for line in up["data"].splitlines()]
        assert len(rows) == N_CITIES
        assert {r["endpoint"] for r in rows} == {endpoint}
        assert {r["run_id"] for r in rows} == {run_id}
        assert set(rows[0]) == {"city_id", "endpoint", "ingested_at", "run_id", "payload"}
        assert FAKE_KEY not in up["data"]
    assert FAKE_KEY not in caplog.text
    assert FAKE_KEY not in json.dumps(body)


@responses.activate
def test_each_run_creates_new_objects(storage, env):
    _mock_owm()
    first, _ = fn_main.owm_ingest(BOTH)
    second, _ = fn_main.owm_ingest(BOTH)
    assert first["run_id"] != second["run_id"]
    assert len({u["name"] for u in storage.uploads}) == 4


@pytest.mark.parametrize("missing", ["LANDING_BUCKET", "OWM_API_KEY"])
def test_missing_env_returns_500_without_values(storage, env, monkeypatch, missing):
    monkeypatch.delenv(missing)
    body, status = fn_main.owm_ingest(None)
    assert status == 500
    assert missing in body["error"]
    assert FAKE_KEY not in json.dumps(body)
    assert BUCKET not in json.dumps(body)
    assert storage.uploads == []


@responses.activate
def test_partial_failure_returns_500_and_logs_no_key(storage, env, caplog):
    caplog.set_level(logging.DEBUG)
    _mock_owm(current_status=401)
    body, status = fn_main.owm_ingest(BOTH)
    assert status == 500
    assert body["endpoints"]["current"] == {"ok": 0, "ko": N_CITIES}
    assert body["endpoints"]["forecast"] == {"ok": N_CITIES, "ko": 0}
    assert [u["name"].split("/")[1] for u in storage.uploads] == ["forecast"]
    assert FAKE_KEY not in caplog.text
    assert FAKE_KEY not in json.dumps(body)


@responses.activate
def test_upload_failure_returns_500(storage, env, caplog, monkeypatch):
    class Boom(Exception):
        pass

    def fail(*_a, **_k):
        raise Boom(f"secret detail {FAKE_KEY}")

    monkeypatch.setattr(FakeBlob, "upload_from_string", fail)
    _mock_owm()
    body, status = fn_main.owm_ingest(None)
    assert status == 500
    assert body["endpoints"]["current"]["upload_error"] == "Boom"
    assert FAKE_KEY not in caplog.text
    assert FAKE_KEY not in json.dumps(body)


@responses.activate
def test_main_loads_with_package_folder_as_source_root(env, monkeypatch):
    """Cloud Functions deploys the package folder as root: main.py is top-level."""
    monkeypatch.syspath_prepend(str(PKG_DIR))
    for name in ("main", "client", "core"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    spec = importlib.util.spec_from_file_location("main", PKG_DIR / "main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["main"] = module
    spec.loader.exec_module(module)

    fake = FakeStorage()
    monkeypatch.setattr(module, "_storage_client", lambda: fake)
    _mock_owm()
    body, status = module.owm_ingest(BOTH)

    assert status == 200
    assert module.__package__ in ("", None)
    assert len(fake.uploads) == 2
    for name in ("main", "client", "core"):
        sys.modules.pop(name, None)


# --- DP-021: TheLook cities, hourly current, daily forecast -------------------------


def _at(monkeypatch, when):
    monkeypatch.setattr(fn_main, "_utcnow", lambda: when)


def _calls(url):
    return [c for c in responses.calls if c.request.url.startswith(url)]


@responses.activate
def test_default_run_outside_06_rome_fetches_current_only(storage, env, monkeypatch):
    _at(monkeypatch, datetime(2026, 3, 5, 6, 0, tzinfo=timezone.utc))  # 07:00 Rome (CET)
    _mock_owm()
    body, status = fn_main.owm_ingest(None)
    assert status == 200
    assert list(body["endpoints"]) == ["current"]
    assert len(responses.calls) == N_CITIES  # one call per city, throttled at 1 call/s
    assert [u["name"].split("/")[1] for u in storage.uploads] == ["current"]


@responses.activate
@pytest.mark.parametrize(
    "when",
    [
        datetime(2026, 1, 15, 5, 0, tzinfo=timezone.utc),  # 06:00 Rome, CET (UTC+1)
        datetime(2026, 7, 15, 4, 59, tzinfo=timezone.utc),  # 06:59 Rome, CEST (UTC+2)
    ],
)
def test_forecast_included_at_06_rome_dst_aware(storage, env, monkeypatch, when):
    _at(monkeypatch, when)
    _mock_owm()
    body, status = fn_main.owm_ingest(None)
    assert status == 200
    assert list(body["endpoints"]) == ["current", "forecast"]
    assert len(responses.calls) == 2 * N_CITIES
    assert 2 * N_CITIES <= 300  # at 1 call/s, below the 300 s timeout
    assert len(_calls(CURRENT_URL)) == N_CITIES and len(_calls(FORECAST_URL)) == N_CITIES


@responses.activate
@pytest.mark.parametrize(
    "when",
    [
        datetime(2026, 1, 15, 6, 0, tzinfo=timezone.utc),  # 07:00 Rome CET
        datetime(2026, 7, 15, 5, 0, tzinfo=timezone.utc),  # 07:00 Rome CEST
        datetime(2026, 7, 15, 3, 59, tzinfo=timezone.utc),  # 05:59 Rome CEST
    ],
)
def test_forecast_skipped_outside_06_rome(storage, env, monkeypatch, when):
    _at(monkeypatch, when)
    _mock_owm()
    body, _ = fn_main.owm_ingest(None)
    assert list(body["endpoints"]) == ["current"]
    assert _calls(FORECAST_URL) == []


@responses.activate
def test_endpoints_param_forces_selection(storage, env, monkeypatch):
    _at(monkeypatch, datetime(2026, 1, 15, 5, 0, tzinfo=timezone.utc))  # 06:00 Rome
    _mock_owm()
    body, _ = fn_main.owm_ingest(FakeRequest(endpoints="current"))
    assert list(body["endpoints"]) == ["current"]
    assert _calls(FORECAST_URL) == []

    _at(monkeypatch, datetime(2026, 1, 15, 6, 0, tzinfo=timezone.utc))  # 07:00 Rome
    body, _ = fn_main.owm_ingest(FakeRequest(endpoints="current,forecast"))
    assert list(body["endpoints"]) == ["current", "forecast"]
    assert len(_calls(FORECAST_URL)) == N_CITIES


@responses.activate
def test_invalid_endpoints_param_returns_400_without_calls(storage, env):
    body, status = fn_main.owm_ingest(FakeRequest(endpoints="current,bogus"))
    assert status == 400
    assert len(responses.calls) == 0 and storage.uploads == []


@responses.activate
def test_thelook_fields_only_on_thelook_cities(storage, env, caplog):
    caplog.set_level(logging.DEBUG)
    _mock_owm()
    body, status = fn_main.owm_ingest(BOTH)
    assert status == 200
    for up in storage.uploads:
        rows = [json.loads(line) for line in up["data"].splitlines()]
        assert len(rows) == N_CITIES
        italian = [r for r in rows if "-" not in r["city_id"]]
        thelook = [r for r in rows if "-" in r["city_id"]]
        assert len(italian) == N_ITALIAN and len(thelook) == N_THELOOK
        base = {"city_id", "endpoint", "ingested_at", "run_id", "payload"}
        assert all(set(r) == base for r in italian)
        assert all(set(r) == base | {"thelook_country", "thelook_city", "timezone"} for r in thelook)
        shanghai = next(r for r in thelook if r["city_id"] == "cn-shanghai")
        assert (shanghai["thelook_country"], shanghai["thelook_city"], shanghai["timezone"]) == (
            "China", "Shanghai", "Asia/Shanghai",
        )
        assert FAKE_KEY not in up["data"]
    assert FAKE_KEY not in caplog.text
    assert FAKE_KEY not in json.dumps(body)
