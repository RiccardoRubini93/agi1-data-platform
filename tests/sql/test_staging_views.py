"""Render the staging view templates (no network) and check names and placeholders."""
import re
from pathlib import Path

import pytest

SQL_DIR = Path(__file__).resolve().parents[2] / "infra" / "modules" / "platform" / "sql"
VARS = {"project_id": "test-project", "raw_dataset": "agi1_dev_raw"}
VIEWS = {
    "stg_owm__current_weather.sql": "agi1_dev_raw.owm_current_weather",
    "stg_owm__forecast_3h.sql": "agi1_dev_raw.owm_forecast_3h",
}


def render(name: str) -> str:
    sql = (SQL_DIR / name).read_text()
    for key, value in VARS.items():
        sql = sql.replace("${" + key + "}", value)
    return sql


@pytest.mark.parametrize("name,table", VIEWS.items())
def test_renders_without_placeholders(name, table):
    sql = render(name)
    assert "${" not in sql
    assert f"`test-project.{table}`" in sql


@pytest.mark.parametrize("name", VIEWS)
def test_no_select_star_and_exposes_dt(name):
    sql = render(name)
    assert not re.search(r"SELECT\s+\*", sql, re.IGNORECASE)
    assert re.search(r"^\s+dt,$", sql, re.MULTILINE)
    assert "ROW_NUMBER()" in sql and "rn = 1" in sql


def test_columns_and_keys():
    cur = render("stg_owm__current_weather.sql")
    fc = render("stg_owm__forecast_3h.sql")
    for col in ("observed_at", "temp_c", "weather_description", "ingested_at", "run_id"):
        assert col in cur
    assert "pop" in fc and "forecast_for" in fc and "UNNEST(JSON_QUERY_ARRAY(" in fc
    assert "PARTITION BY r.city_id, r.dt," in fc
