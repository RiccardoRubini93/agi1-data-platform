import pytest

from pipelines.ingestion.openweathermap import client as owm_client

FAKE_KEY = "TESTKEY-123"
CURRENT_URL = "https://api.openweathermap.org/data/2.5/weather"
FORECAST_URL = "https://api.openweathermap.org/data/2.5/forecast"


@pytest.fixture(autouse=True)
def no_real_sleep(monkeypatch):
    """Never sleep for real (backoff and throttle)."""
    monkeypatch.setattr(owm_client.time, "sleep", lambda _s: None)


@pytest.fixture
def api_key(monkeypatch):
    monkeypatch.setenv("OWM_API_KEY", FAKE_KEY)
    return FAKE_KEY


def current_payload(name="Synthetic City", lat=10.0, lon=20.0):
    """Synthetic payload with the shape of OWM /weather (not a real response)."""
    return {
        "coord": {"lon": lon, "lat": lat},
        "weather": [{"id": 800, "main": "Clear", "description": "clear sky", "icon": "01d"}],
        "main": {"temp": 21.5, "feels_like": 21.0, "pressure": 1015, "humidity": 55},
        "wind": {"speed": 3.2, "deg": 180},
        "dt": 1700000000,
        "name": name,
    }


def forecast_payload(name="Synthetic City"):
    """Synthetic payload with the shape of OWM /forecast (not a real response)."""
    return {
        "cnt": 2,
        "list": [
            {
                "dt": 1700000000 + 10800 * i,
                "main": {"temp": 20.0 + i, "humidity": 50},
                "weather": [{"id": 800, "main": "Clear", "description": "clear sky"}],
                "wind": {"speed": 2.0, "deg": 90},
                "dt_txt": f"2023-11-14 {22 + i * 3 - (24 if i else 0):02d}:13:20",
            }
            for i in range(2)
        ],
        "city": {"name": name, "coord": {"lat": 10.0, "lon": 20.0}, "country": "XX"},
    }
