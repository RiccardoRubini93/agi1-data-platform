"""Render the mart view templates (no network) and check names and placeholders."""
import csv
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "infra" / "modules" / "platform" / "sql"
CITIES_CSV = ROOT / "pipelines" / "ingestion" / "openweathermap" / "cities.csv"
MAIN_TF = ROOT / "infra" / "modules" / "platform" / "main.tf"
VARS = {
    "project_id": "test-project",
    "staging_dataset": "agi1_dev_staging",
    "mart_dataset": "agi1_dev_mart",
}
VIEWS = ["dim_city.sql", "fct_weather_daily.sql", "fct_forecast_latest.sql"]

FOR_RE = re.compile(r"%\{ for i, c in cities ~\}\n(.*?)%\{ endfor ~\}\n", re.DOTALL)


def load_cities():
    with CITIES_CSV.open() as f:
        return list(csv.DictReader(f))


def render(name: str) -> str:
    """Minimal templatefile() emulation: the cities loop plus ${var} substitution."""
    sql = (SQL_DIR / name).read_text()

    def loop(match):
        body = match.group(1)
        out = []
        for i, c in enumerate(load_cities()):
            line = body.replace('${i == 0 ? "" : ", "}', "" if i == 0 else ", ")
            for field in ("city_id", "name", "country"):
                line = line.replace("${jsonencode(c.%s)}" % field, json.dumps(c[field], ensure_ascii=False))
            for field in ("lat", "lon"):
                line = line.replace("${c.%s}" % field, str(float(c[field])))
            out.append(line)
        return "".join(out)

    sql = FOR_RE.sub(loop, sql)
    for key, value in VARS.items():
        sql = sql.replace("${" + key + "}", value)
    return sql


@pytest.mark.parametrize("name", VIEWS)
def test_renders_without_placeholders(name):
    sql = render(name)
    assert "${" not in sql and "%{" not in sql


@pytest.mark.parametrize("name", VIEWS)
def test_no_select_star(name):
    assert not re.search(r"SELECT\s+\*|\.\*", render(name), re.IGNORECASE)


def test_dim_city_contains_all_csv_cities():
    cities = load_cities()
    assert len(cities) == 10
    sql = render("dim_city.sql")
    assert sql.count("STRUCT(") == len(cities)
    for c in cities:
        assert json.dumps(c["city_id"]) + " AS city_id" in sql
        assert json.dumps(c["name"], ensure_ascii=False) + " AS name" in sql
        assert f"CAST({float(c['lat'])} AS FLOAT64) AS lat" in sql
        assert f"CAST({float(c['lon'])} AS FLOAT64) AS lon" in sql


def test_dim_city_escapes_strings():
    # jsonencode() output is a valid BigQuery double-quoted literal
    assert json.dumps('Quote" and \\ slash') == '"Quote\\" and \\\\ slash"'
    assert "jsonencode(c.name)" in (SQL_DIR / "dim_city.sql").read_text()


def test_fct_weather_daily():
    sql = render("fct_weather_daily.sql")
    assert "`test-project.agi1_dev_staging.stg_owm__current_weather`" in sql
    assert "`test-project.agi1_dev_mart.dim_city`" in sql
    assert "PARTITION BY city_id, dt ORDER BY observed_at DESC" in sql
    assert "rn = 1" in sql and "city_name" in sql


def test_fct_forecast_latest():
    sql = render("fct_forecast_latest.sql")
    assert "`test-project.agi1_dev_staging.stg_owm__forecast_3h`" in sql
    assert "`test-project.agi1_dev_mart.dim_city`" in sql
    assert "MAX(dt) OVER (PARTITION BY city_id)" in sql
    for col in ("issued_dt", "forecast_for", "pop", "city_name"):
        assert col in sql


def test_terraform_wiring():
    tf = MAIN_TF.read_text()
    assert "csvdecode(file(" in tf and "openweathermap/cities.csv" in tf
    assert 'card = "dp-015"' in tf
    assert "allUsers" not in tf and "allAuthenticatedUsers" not in tf
    assert tf.count("Weather data © OpenWeather (ODbL)") >= 3 + 5
