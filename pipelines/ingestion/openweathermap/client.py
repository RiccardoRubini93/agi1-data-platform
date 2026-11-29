"""Minimal OpenWeatherMap client (free plan endpoints only).

The API key travels in the query string (``appid``), so this module never
puts the real URL in a log line or an exception: errors are raised as
``OwmError`` with a redacted URL and ``from None`` (the original
``requests`` exception message would contain the full URL).
"""

from __future__ import annotations

import logging
import time
from urllib.parse import urlencode

import requests

BASE_URL = "https://api.openweathermap.org/data/2.5"
TIMEOUT_SECONDS = 10
MAX_ATTEMPTS = 3
MIN_INTERVAL_SECONDS = 1.0
BACKOFF_BASE_SECONDS = 1.0
REDACTED = "***"

log = logging.getLogger(__name__)

# urllib3 logs request paths (including the query string) at DEBUG level.
logging.getLogger("urllib3").setLevel(logging.WARNING)


class OwmError(Exception):
    """Raised on any failed OpenWeatherMap call. The message never contains the API key."""


class OwmClient:
    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        sleep=None,
        clock=time.monotonic,
        min_interval: float = MIN_INTERVAL_SECONDS,
        backoff_base: float = BACKOFF_BASE_SECONDS,
    ) -> None:
        if not api_key:
            raise ValueError("api_key must not be empty")
        self._api_key = api_key
        self._session = session or requests.Session()
        # Resolved at call time when None, so tests can patch time.sleep.
        self._sleep = sleep
        self._clock = clock
        self._min_interval = min_interval
        self._backoff_base = backoff_base
        self._last_call: float | None = None

    def fetch_current(self, lat: float, lon: float) -> dict:
        return self._get("weather", lat, lon)

    def fetch_forecast(self, lat: float, lon: float) -> dict:
        return self._get("forecast", lat, lon)

    def _do_sleep(self, seconds: float) -> None:
        (self._sleep or time.sleep)(seconds)

    def _throttle(self) -> None:
        if self._last_call is not None:
            wait = self._min_interval - (self._clock() - self._last_call)
            if wait > 0:
                self._do_sleep(wait)
        self._last_call = self._clock()

    def _get(self, path: str, lat: float, lon: float) -> dict:
        url = f"{BASE_URL}/{path}"
        params = {"lat": lat, "lon": lon, "units": "metric"}
        safe_url = f"{url}?{urlencode({**params, 'appid': REDACTED}, safe='*')}"
        reason = "unknown"

        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._throttle()
            retryable = False
            try:
                resp = self._session.get(
                    url,
                    params={**params, "appid": self._api_key},
                    timeout=TIMEOUT_SECONDS,
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                # Only the class name: str(exc) would include the full URL.
                reason = type(exc).__name__
                retryable = True
            except requests.RequestException as exc:
                raise OwmError(f"GET {safe_url} failed: {type(exc).__name__}") from None
            else:
                status = resp.status_code
                if status == 200:
                    try:
                        return resp.json()
                    except ValueError:
                        raise OwmError(f"GET {safe_url} returned invalid JSON") from None
                reason = f"HTTP {status}"
                retryable = status == 429 or status >= 500

            if not retryable:
                raise OwmError(f"GET {safe_url} failed: {reason}") from None
            if attempt < MAX_ATTEMPTS:
                delay = self._backoff_base * 2 ** (attempt - 1)
                log.warning(
                    "GET %s failed (%s), attempt %d/%d, retrying in %.1fs",
                    safe_url, reason, attempt, MAX_ATTEMPTS, delay,
                )
                self._do_sleep(delay)

        raise OwmError(
            f"GET {safe_url} failed after {MAX_ATTEMPTS} attempts: {reason}"
        ) from None
