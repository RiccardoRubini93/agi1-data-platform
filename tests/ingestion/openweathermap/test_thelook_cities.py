"""Validazione offline del seed delle città TheLook (nessuna rete)."""

import csv
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

OWM_DIR = Path(__file__).resolve().parents[3] / "pipelines" / "ingestion" / "openweathermap"

EXPECTED_PAIRS = [
    ("China", "Shanghai"),
    ("China", "Beijing"),
    ("South Korea", "Seoul"),
    ("China", "Shenzhen"),
    ("China", "Dongguan"),
    ("China", "Chengdu"),
    ("Japan", "Tokyo"),
    ("United States", "New York"),
    ("China", "Foshan"),
    ("China", "Wuhan"),
    ("China", "Tianjin"),
    ("China", "Suzhou"),
    ("China", "Wenzhou"),
    ("Brasil", "São Paulo"),
    ("China", "Zhengzhou"),
    ("China", "Guangzhou"),
    ("Brasil", "Salvador"),
    ("China", "Fuzhou"),
    ("China", "Hangzhou"),
    ("United Kingdom", "London"),
    ("China", "Nanjing"),
    ("Spain", "Madrid"),
    ("United States", "Los Angeles"),
    ("China", "Harbin"),
    ("China", "Shan Tou"),
    ("South Korea", "Busan"),
    ("China", "Chongqing"),
    ("China", "Handan"),
    ("China", "Xi'an"),
    ("United States", "Houston"),
    ("France", "Paris"),
    ("France", "Marseille"),
    ("France", "Toulouse"),
    ("Germany", "Berlin"),
    ("Germany", "Hamburg"),
    ("Germany", "München"),
    ("Australia", "Sydney"),
    ("Australia", "Melbourne"),
    ("Australia", "Brisbane"),
    ("Belgium", "Antwerp"),
    ("Belgium", "Ghent"),
    ("Belgium", "Brussels"),
    ("Poland", "Bogatynia"),
    ("Poland", "Gorzów Wielkopolski"),
]

# country: (lat_min, lat_max, lon_min, lon_max), box larghe
BOXES = {
    "China": (18, 54, 73, 135),
    "South Korea": (33, 39, 124, 131),
    "Japan": (24, 46, 122, 146),
    "United States": (24, 50, -125, -66),
    "Brasil": (-34, 6, -74, -34),
    "United Kingdom": (49, 61, -9, 2),
    "Spain": (35, 44, -10, 5),
    "France": (41, 52, -6, 10),
    "Germany": (47, 55, 5, 16),
    "Australia": (-44, -10, 112, 154),
    "Belgium": (49, 52, 2, 7),
    "Poland": (49, 55, 14, 24),
}


def _read(name):
    with open(OWM_DIR / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def rows():
    return _read("thelook_cities.csv")


def test_header():
    with open(OWM_DIR / "thelook_cities.csv", encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    assert header == ["city_id", "thelook_country", "thelook_city", "lat", "lon", "timezone"]


def test_rows_match_expected_and_unique_ids(rows):
    assert len(rows) == len(EXPECTED_PAIRS) == 44
    ids = [r["city_id"] for r in rows]
    assert len(set(ids)) == len(rows)
    assert all(i.isascii() and i == i.lower() and " " not in i for i in ids)


def test_ids_do_not_collide_with_italian_cities(rows):
    italian = {r["city_id"] for r in _read("cities.csv")}
    assert italian.isdisjoint({r["city_id"] for r in rows})


def test_pairs_match_thelook_in_order(rows):
    assert [(r["thelook_country"], r["thelook_city"]) for r in rows] == EXPECTED_PAIRS


def test_coordinate_ranges(rows):
    for r in rows:
        assert -90 <= float(r["lat"]) <= 90, r["city_id"]
        assert -180 <= float(r["lon"]) <= 180, r["city_id"]


def test_four_decimals(rows):
    for r in rows:
        for k in ("lat", "lon"):
            assert len(r[k].split(".")[1]) == 4, (r["city_id"], k)


def test_timezone_valid(rows):
    for r in rows:
        ZoneInfo(r["timezone"])


def test_country_bounding_boxes(rows):
    for r in rows:
        lat_min, lat_max, lon_min, lon_max = BOXES[r["thelook_country"]]
        assert lat_min <= float(r["lat"]) <= lat_max, r["city_id"]
        assert lon_min <= float(r["lon"]) <= lon_max, r["city_id"]


def test_new_countries_ids_and_timezones(rows):
    by_id = {r["city_id"]: r for r in rows}
    assert by_id["de-munchen"]["thelook_city"] == "München"
    assert by_id["pl-gorzow-wielkopolski"]["thelook_city"] == "Gorzów Wielkopolski"
    assert by_id["au-sydney"]["timezone"] == "Australia/Sydney"
    assert by_id["au-melbourne"]["timezone"] == "Australia/Melbourne"
    assert by_id["au-brisbane"]["timezone"] == "Australia/Brisbane"
    assert {by_id[i]["timezone"] for i in by_id if i.startswith("be-")} == {"Europe/Brussels"}
    assert {by_id[i]["timezone"] for i in by_id if i.startswith("pl-")} == {"Europe/Warsaw"}
    for r in rows:
        assert r["city_id"].split("-")[0].isalpha() and len(r["city_id"].split("-")[0]) == 2


def test_not_thelook_fake_coordinates(rows):
    by_city = {r["thelook_city"]: r for r in rows}
    assert float(by_city["Shanghai"]["lon"]) > 121
    assert float(by_city["Beijing"]["lat"]) > 39


def test_load_cities_is_union_with_unique_ids():
    from pipelines.ingestion.openweathermap import core

    cities = core.load_cities()
    ids = [c["city_id"] for c in cities]
    assert len(cities) == len(_read("cities.csv")) + len(_read("thelook_cities.csv"))
    assert len(set(ids)) == len(cities)


def test_load_cities_duplicate_city_id_is_an_error(tmp_path):
    from pipelines.ingestion.openweathermap import core

    dup = tmp_path / "dup.csv"
    dup.write_text("city_id,name,country,lat,lon\nrome,Roma,IT,41.9,12.5\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate city_id: rome"):
        core.load_cities((core.CITIES_CSV, dup))
