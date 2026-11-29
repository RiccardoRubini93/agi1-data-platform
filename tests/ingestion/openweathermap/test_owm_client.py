import logging

import pytest
import requests
import responses

from pipelines.ingestion.openweathermap.client import OwmClient, OwmError

from conftest import CURRENT_URL, FAKE_KEY, FORECAST_URL, current_payload, forecast_payload


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def client(sleeps):
    return OwmClient(FAKE_KEY, sleep=sleeps.append)


@responses.activate
def test_fetch_current_success_sends_expected_params(client):
    responses.add(responses.GET, CURRENT_URL, json=current_payload(), status=200)
    assert client.fetch_current(41.9028, 12.4964)["name"] == "Synthetic City"
    assert len(responses.calls) == 1
    qs = responses.calls[0].request.params
    assert qs["lat"] == "41.9028" and qs["lon"] == "12.4964"
    assert qs["units"] == "metric" and qs["appid"] == FAKE_KEY


@responses.activate
def test_fetch_forecast_success(client):
    responses.add(responses.GET, FORECAST_URL, json=forecast_payload(), status=200)
    data = client.fetch_forecast(1.0, 2.0)
    assert len(data["list"]) == 2 and "city" in data


@responses.activate
def test_timeout_param_is_10_seconds(client):
    responses.add(responses.GET, CURRENT_URL, json=current_payload(), status=200)
    client.fetch_current(1.0, 2.0)
    assert responses.calls[0].request.req_kwargs["timeout"] == 10


@responses.activate
def test_429_then_success_retries_with_backoff(client, sleeps):
    responses.add(responses.GET, CURRENT_URL, status=429)
    responses.add(responses.GET, CURRENT_URL, json=current_payload(), status=200)
    assert client.fetch_current(1.0, 2.0)["name"] == "Synthetic City"
    assert len(responses.calls) == 2
    assert 1.0 in sleeps  # backoff base


@responses.activate
def test_exponential_backoff_and_max_3_attempts_on_500(client, sleeps):
    responses.add(responses.GET, CURRENT_URL, status=500)
    with pytest.raises(OwmError):
        client.fetch_current(1.0, 2.0)
    assert len(responses.calls) == 3
    assert [s for s in sleeps if s >= 1.0] == [1.0, 2.0]


@pytest.mark.parametrize("status", [401, 403, 404])
@responses.activate
def test_no_retry_on_client_errors(client, status):
    responses.add(responses.GET, CURRENT_URL, status=status)
    with pytest.raises(OwmError):
        client.fetch_current(1.0, 2.0)
    assert len(responses.calls) == 1


@responses.activate
def test_timeout_is_retried(client):
    responses.add(responses.GET, CURRENT_URL, body=requests.ConnectTimeout("t"))
    responses.add(responses.GET, CURRENT_URL, json=current_payload(), status=200)
    assert client.fetch_current(1.0, 2.0)["name"] == "Synthetic City"
    assert len(responses.calls) == 2


@responses.activate
def test_error_redacts_key_401(client, caplog):
    caplog.set_level(logging.DEBUG)
    responses.add(responses.GET, CURRENT_URL, status=401)
    with pytest.raises(OwmError) as ei:
        client.fetch_current(1.0, 2.0)
    assert FAKE_KEY not in str(ei.value)
    assert FAKE_KEY not in repr(ei.value)
    assert FAKE_KEY not in caplog.text
    assert "appid=***" in str(ei.value)
    assert ei.value.__cause__ is None and ei.value.__suppress_context__


@responses.activate
def test_error_redacts_key_500_after_retries(client, caplog):
    caplog.set_level(logging.DEBUG)
    responses.add(responses.GET, CURRENT_URL, status=500)
    with pytest.raises(OwmError) as ei:
        client.fetch_current(1.0, 2.0)
    assert FAKE_KEY not in str(ei.value)
    assert FAKE_KEY not in caplog.text
    assert "retrying" in caplog.text  # the retry warnings were actually logged


@responses.activate
def test_error_redacts_key_on_timeout(client, caplog):
    caplog.set_level(logging.DEBUG)
    # requests puts the full URL (with the key) in this kind of message.
    leaky = requests.ConnectTimeout(f"timed out: {CURRENT_URL}?appid={FAKE_KEY}")
    responses.add(responses.GET, CURRENT_URL, body=leaky)
    with pytest.raises(OwmError) as ei:
        client.fetch_current(1.0, 2.0)
    assert len(responses.calls) == 3
    assert FAKE_KEY not in str(ei.value)
    assert FAKE_KEY not in caplog.text
    assert ei.value.__cause__ is None and ei.value.__suppress_context__


def test_throttle_max_one_call_per_second():
    now = [100.0]
    sleeps = []
    c = OwmClient(FAKE_KEY, sleep=sleeps.append, clock=lambda: now[0])
    with responses.RequestsMock() as rsps:
        rsps.add(responses.GET, CURRENT_URL, json=current_payload(), status=200)
        c.fetch_current(1.0, 2.0)
        now[0] += 0.25
        c.fetch_current(1.0, 2.0)
    assert sleeps == [pytest.approx(0.75)]


def test_empty_key_rejected():
    with pytest.raises(ValueError):
        OwmClient("")
