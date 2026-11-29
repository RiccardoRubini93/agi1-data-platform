"""DP-023: render fct_weather_daily_city (no network) and check the TheLook cities and columns."""
import csv
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "infra" / "modules" / "platform" / "sql"
SEED_CSV = ROOT / "pipelines" / "ingestion" / "openweathermap" / "thelook_cities.csv"
MAIN_TF = ROOT / "infra" / "modules" / "platform" / "main.tf"
VARS = {"project_id": "test-project", "staging_dataset": "agi1_dev_staging"}
FOR_RE = re.compile(r"%\{ for i, c in thelook_cities ~\}\n(.*?)%\{ endfor ~\}\n", re.DOTALL)
COLUMNS = [
    "city_id", "thelook_country", "thelook_city", "lat", "lon", "timezone", "local_date",
    "n_obs", "temp_min_c", "temp_max_c", "temp_mean_c", "humidity_mean_pct", "wind_max_ms",
    "rain_mm", "rainy_hours", "snow_hours", "is_complete_day",
]


def seed():
    with SEED_CSV.open() as f:
        return list(csv.DictReader(f))


def render() -> str:
    """Minimal templatefile() emulation: the thelook_cities loop plus ${var} substitution."""
    sql = (SQL_DIR / "fct_weather_daily_city.sql").read_text()

    def loop(match):
        out = []
        for i, c in enumerate(seed()):
            line = match.group(1).replace('${i == 0 ? "" : ", "}', "" if i == 0 else ", ")
            for field in ("city_id", "thelook_country", "thelook_city", "timezone"):
                line = line.replace("${jsonencode(c.%s)}" % field, json.dumps(c[field], ensure_ascii=False))
            for field in ("lat", "lon"):
                line = line.replace("${c.%s}" % field, str(float(c[field])))
            out.append(line)
        return "".join(out)

    sql = FOR_RE.sub(loop, sql)
    for key, value in VARS.items():
        sql = sql.replace("${" + key + "}", value)
    return sql


def test_no_placeholders():
    sql = render()
    assert "${" not in sql and "%{" not in sql


def test_no_select_star():
    assert not re.search(r"SELECT\s+\*|\.\*", render(), re.IGNORECASE)


def test_reads_expected_staging_view():
    assert "`test-project.agi1_dev_staging.stg_owm__current_weather`" in render()


def test_seed_cities_with_timezone():
    cities = seed()
    assert len(cities) == len({c["city_id"] for c in cities}) > 0
    sql = render()
    assert sql.count("STRUCT(") == len(cities)
    for c in cities:
        row = next(line for line in sql.splitlines() if json.dumps(c["city_id"]) + " AS city_id" in line)
        assert json.dumps(c["thelook_country"], ensure_ascii=False) + " AS thelook_country" in row
        assert json.dumps(c["thelook_city"], ensure_ascii=False) + " AS thelook_city" in row
        assert f"CAST({float(c['lat'])} AS FLOAT64) AS lat" in row
        assert f"CAST({float(c['lon'])} AS FLOAT64) AS lon" in row
        assert json.dumps(c["timezone"]) + " AS timezone" in row


def test_output_columns_and_logic():
    sql = render()
    final = sql[sql.rindex("\nSELECT\n"):]
    for col in COLUMNS:
        assert re.search(r"\b%s\b" % col, final), col
    assert "DATE(s.observed_at, c.timezone) AS local_date" in sql
    assert "DATETIME_TRUNC(DATETIME(s.observed_at, c.timezone), HOUR)" in sql
    assert "ORDER BY s.ingested_at DESC" in sql
    assert "COUNT(*) >= 20 AS is_complete_day" in sql
    assert "COALESCE(SUM(rain_1h_mm), 0) AS rain_mm" in sql


def test_staging_adds_rain_snow_without_removing_columns():
    sql = (SQL_DIR / "stg_owm__current_weather.sql").read_text()
    for col in ("rain_1h_mm", "snow_1h_mm", "weather_main", "ingested_at", "run_id", "dt", "observed_at"):
        assert col in sql
    assert "PARTITION BY city_id, LAX_INT64(JSON_QUERY(payload, '$.dt'))" in sql


def test_terraform_resource():
    tf = MAIN_TF.read_text()
    block = tf[tf.index('resource "google_bigquery_table" "mart_weather_daily_city_view"'):]
    assert 'table_id            = "fct_weather_daily_city"' in block
    assert "Weather data © OpenWeather (ODbL)" in block
    assert "dp023_labels" in block and '"dp-023"' in tf
    assert "deletion_protection = false" in block
    assert "use_legacy_sql = false" in block
