"""DP-025: render the weather history views (no network) and check cities, columns and wiring."""
import csv
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "infra" / "modules" / "platform" / "sql"
OWM_DIR = ROOT / "pipelines" / "ingestion" / "openweathermap"
MAIN_TF = ROOT / "infra" / "modules" / "platform" / "main.tf"
VARS = {
    "project_id": "test-project",
    "staging_dataset": "agi1_dev_staging",
    "mart_dataset": "agi1_dev_mart",
}
FOR_RE = re.compile(r"%\{ for i, c in weather_cities ~\}\n(.*?)%\{ endfor ~\}\n", re.DOTALL)
VIEWS = ["fct_weather_hourly.sql", "fct_weather_daily_history.sql", "fct_forecast_history.sql"]
WITH_CITIES = ["fct_weather_hourly.sql", "fct_forecast_history.sql"]


def read_csv(name):
    with (OWM_DIR / name).open() as f:
        return list(csv.DictReader(f))


def weather_cities():
    """Mirror of local.weather_cities in main.tf."""
    italian = [
        {"city_id": c["city_id"], "city_name": c["name"], "thelook_country": "", "thelook_city": "",
         "lat": c["lat"], "lon": c["lon"], "timezone": "Europe/Rome"}
        for c in read_csv("cities.csv")
    ]
    thelook = [
        {"city_id": c["city_id"], "city_name": c["thelook_city"], "thelook_country": c["thelook_country"],
         "thelook_city": c["thelook_city"], "lat": c["lat"], "lon": c["lon"], "timezone": c["timezone"]}
        for c in read_csv("thelook_cities.csv")
    ]
    return italian + thelook


def render(name: str) -> str:
    """Minimal templatefile() emulation: the weather_cities loop plus ${var} substitution."""
    sql = (SQL_DIR / name).read_text()

    def loop(match):
        out = []
        for i, c in enumerate(weather_cities()):
            line = match.group(1).replace('${i == 0 ? "" : ", "}', "" if i == 0 else ", ")
            for field in ("city_id", "city_name", "thelook_country", "thelook_city", "timezone"):
                line = line.replace("${jsonencode(c.%s)}" % field, json.dumps(c[field], ensure_ascii=False))
            for field in ("lat", "lon"):
                line = line.replace("${c.%s}" % field, str(float(c[field])))
            out.append(line)
        return "".join(out)

    sql = FOR_RE.sub(loop, sql)
    for key, value in VARS.items():
        sql = sql.replace("${" + key + "}", value)
    return sql


def final_select(sql: str) -> str:
    return sql[sql.rindex("\nSELECT\n"):]


@pytest.mark.parametrize("name", VIEWS)
def test_renders_without_placeholders(name):
    sql = render(name)
    assert "${" not in sql and "%{" not in sql


@pytest.mark.parametrize("name", VIEWS)
def test_no_select_star(name):
    assert not re.search(r"SELECT\s+\*|\.\*", render(name), re.IGNORECASE)


def test_city_list_is_54_unique():
    cities = weather_cities()
    assert len(read_csv("cities.csv")) == 10
    assert len(cities) == 10 + len(read_csv("thelook_cities.csv"))
    assert len(cities) == 54
    assert len({c["city_id"] for c in cities}) == 54


@pytest.mark.parametrize("name", WITH_CITIES)
def test_all_cities_rendered(name):
    sql = render(name)
    cities = weather_cities()
    assert sql.count("STRUCT(") == len(cities)
    for c in cities:
        row = next(line for line in sql.splitlines() if json.dumps(c["city_id"]) + " AS city_id" in line)
        assert json.dumps(c["city_name"], ensure_ascii=False) + " AS city_name" in row


def test_hourly_cities_have_timezone_and_thelook_keys():
    sql = render("fct_weather_hourly.sql")
    for c in weather_cities():
        row = next(line for line in sql.splitlines() if json.dumps(c["city_id"]) + " AS city_id" in line)
        assert json.dumps(c["timezone"]) + " AS timezone" in row
        assert json.dumps(c["thelook_country"], ensure_ascii=False) + " AS thelook_country" in row
        assert f"CAST({float(c['lat'])} AS FLOAT64) AS lat" in row
    italian = [c for c in weather_cities() if not c["thelook_country"]]
    assert len(italian) == 10 and all(c["timezone"] == "Europe/Rome" for c in italian)
    assert "NULLIF(thelook_country, '') AS thelook_country" in sql
    assert "NULLIF(thelook_city, '') AS thelook_city" in sql


def test_hourly_logic_and_columns():
    sql = render("fct_weather_hourly.sql")
    assert "`test-project.agi1_dev_staging.stg_owm__current_weather`" in sql
    assert "DATE(s.observed_at, c.timezone) AS local_date" in sql
    assert "EXTRACT(HOUR FROM DATETIME(s.observed_at, c.timezone)) AS local_hour" in sql
    assert "PARTITION BY c.city_id, DATETIME_TRUNC(DATETIME(s.observed_at, c.timezone), HOUR)" in sql
    assert "ORDER BY s.ingested_at DESC" in sql
    assert "WHERE rn = 1" in sql
    final = final_select(sql)
    for col in ("city_id", "city_name", "local_date", "local_hour", "observed_at", "timezone",
                "temp_c", "feels_like_c", "temp_min_c", "temp_max_c", "pressure_hpa", "humidity_pct",
                "wind_speed_ms", "wind_deg", "clouds_pct", "weather_id", "weather_main",
                "weather_description", "rain_1h_mm", "snow_1h_mm", "dt", "ingested_at", "run_id"):
        assert re.search(r"\b%s\b" % col, final), col


def test_staging_measures_all_exposed_by_hourly():
    stg = (SQL_DIR / "stg_owm__current_weather.sql").read_text()
    stg_cols = stg[stg.index("SELECT") : stg.index("FROM (")]
    hourly = final_select(render("fct_weather_hourly.sql"))
    for col in re.findall(r"^\s+(\w+),?$", stg_cols, re.MULTILINE):
        assert re.search(r"\b%s\b" % col, hourly), col


def test_daily_history_matches_daily_city_aggregates():
    sql = render("fct_weather_daily_history.sql")
    daily_city = (SQL_DIR / "fct_weather_daily_city.sql").read_text()
    assert "`test-project.agi1_dev_mart.fct_weather_hourly`" in sql
    for expr in (
        "MIN(temp_c) AS temp_min_c",
        "MAX(temp_c) AS temp_max_c",
        "AVG(temp_c) AS temp_mean_c",
        "AVG(humidity_pct) AS humidity_mean_pct",
        "MAX(wind_speed_ms) AS wind_max_ms",
        "COALESCE(SUM(rain_1h_mm), 0) AS rain_mm",
        "COUNTIF(COALESCE(rain_1h_mm, 0) > 0 OR weather_main IN ('Rain', 'Drizzle', 'Thunderstorm')) AS rainy_hours",
        "COUNTIF(COALESCE(snow_1h_mm, 0) > 0 OR weather_main = 'Snow') AS snow_hours",
        "COUNT(*) >= 20 AS is_complete_day",
    ):
        assert expr in sql and expr in daily_city, expr
    for col in ("city_id", "city_name", "thelook_country", "thelook_city", "local_date", "n_obs"):
        assert re.search(r"\b%s\b" % col, final_select(sql)), col


def test_forecast_history_keeps_all_issues():
    sql = render("fct_forecast_history.sql")
    assert "`test-project.agi1_dev_staging.stg_owm__forecast_3h`" in sql
    assert "MAX(dt)" not in sql and "OVER" not in sql  # no "latest only" filter
    for col in ("city_id", "city_name", "issued_dt", "ingested_at", "forecast_at", "lead_hours", "pop"):
        assert re.search(r"\b%s\b" % col, final_select(sql)), col
    assert "f.forecast_for AS forecast_at" in sql


def test_existing_views_untouched():
    daily = (SQL_DIR / "fct_weather_daily.sql").read_text()
    assert "PARTITION BY city_id, dt ORDER BY observed_at DESC" in daily
    assert "fct_weather_hourly" not in daily


def test_terraform_wiring():
    tf = MAIN_TF.read_text()
    assert 'dp025_labels = merge(local.labels, { card = "dp-025" })' in tf
    assert 'timezone        = "Europe/Rome"' in tf
    block = tf[tf.index("DP-025: weather history views"):]
    assert "concat(" in block and "local.thelook_cities" in block and "local.cities" in block
    assert block.count("Weather data © OpenWeather (ODbL)") == 3
    for name in ("fct_weather_hourly", "fct_forecast_history", "fct_weather_daily_history"):
        assert name in block
    assert block.count("deletion_protection = false") == 2
    assert block.count("use_legacy_sql = false") == 2
    assert "depends_on = [google_bigquery_table.mart_history_view]" in block
