import json
import logging
from datetime import datetime, timezone

import responses

from pipelines.ingestion.openweathermap import cli

from conftest import CURRENT_URL, FAKE_KEY, FORECAST_URL, current_payload, forecast_payload

FIXED_NOW = datetime(2026, 3, 5, 7, 30, 15, tzinfo=timezone.utc)


def _run(tmp_path, *extra, endpoint="current"):
    return cli.main(["--endpoint", endpoint, "--out-dir", str(tmp_path), *extra])


def test_missing_key_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("OWM_API_KEY", raising=False)
    assert _run(tmp_path) == 2
    assert "OWM_API_KEY" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


@responses.activate
def test_ndjson_layout_and_content(tmp_path, api_key, monkeypatch):
    monkeypatch.setattr(cli, "_utcnow", lambda: FIXED_NOW)
    responses.add(responses.GET, CURRENT_URL, json=current_payload(), status=200)
    assert _run(tmp_path, "--cities", "rome,milan") == 0

    files = list(tmp_path.rglob("*.ndjson"))
    assert len(files) == 1
    f = files[0]
    assert f.parent == tmp_path / "openweathermap" / "current" / "dt=2026-03-05" / "hour=07"
    assert f.name.startswith("run-")

    rows = [json.loads(line) for line in f.read_text().splitlines()]
    assert [r["city_id"] for r in rows] == ["rome", "milan"]
    run_id = f.name[len("run-"):-len(".ndjson")]
    for r in rows:
        assert set(r) == {"city_id", "endpoint", "ingested_at", "run_id", "payload"}
        assert r["endpoint"] == "current"
        assert r["run_id"] == run_id
        assert datetime.fromisoformat(r["ingested_at"]) == FIXED_NOW
        assert r["payload"] == current_payload()
    assert FAKE_KEY not in f.read_text()


@responses.activate
def test_forecast_endpoint(tmp_path, api_key):
    responses.add(responses.GET, FORECAST_URL, json=forecast_payload(), status=200)
    assert _run(tmp_path, "--cities", "bari", endpoint="forecast") == 0
    (f,) = tmp_path.rglob("*.ndjson")
    assert "forecast" in f.parts
    assert json.loads(f.read_text())["payload"]["city"]["country"] == "XX"


@responses.activate
def test_run_ids_are_unique(tmp_path, api_key):
    responses.add(responses.GET, CURRENT_URL, json=current_payload(), status=200)
    _run(tmp_path, "--cities", "rome")
    _run(tmp_path, "--cities", "rome")
    assert len(list(tmp_path.rglob("*.ndjson"))) == 2


@responses.activate
def test_partial_failure_continues_and_exits_1(tmp_path, api_key, caplog):
    caplog.set_level(logging.INFO)
    responses.add(responses.GET, CURRENT_URL, json=current_payload(lat=41.9028), status=200,
                  match=[responses.matchers.query_param_matcher(
                      {"lat": "41.9028", "lon": "12.4964", "units": "metric", "appid": FAKE_KEY})])
    responses.add(responses.GET, CURRENT_URL, status=404)
    assert _run(tmp_path, "--cities", "rome,milan,naples") == 1

    (f,) = tmp_path.rglob("*.ndjson")
    assert [json.loads(line)["city_id"] for line in f.read_text().splitlines()] == ["rome"]
    assert "ok=1 ko=2" in caplog.text
    assert FAKE_KEY not in caplog.text


@responses.activate
def test_all_failed_exits_1_without_file(tmp_path, api_key):
    responses.add(responses.GET, CURRENT_URL, status=401)
    assert _run(tmp_path, "--cities", "rome") == 1
    assert not list(tmp_path.rglob("*.ndjson"))


def test_unknown_city_exits_2(tmp_path, api_key, capsys):
    assert _run(tmp_path, "--cities", "atlantis") == 2
    assert "atlantis" in capsys.readouterr().err


def test_cities_csv_has_ten_italian_cities():
    cities = cli.load_cities((cli.CITIES_CSV,))
    assert len(cities) == 10
    assert list(cities[0]) == ["city_id", "name", "country", "lat", "lon"]
    assert {c["country"] for c in cities} == {"IT"}
    assert {c["name"] for c in cities} == {
        "Roma", "Milano", "Napoli", "Torino", "Palermo",
        "Genova", "Bologna", "Firenze", "Bari", "Venezia",
    }
    for c in cities:
        assert len(c["lat"].split(".")[1]) == 4 and len(c["lon"].split(".")[1]) == 4
