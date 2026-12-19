"""Provider validation / normalisation (no network)."""

from unittest.mock import MagicMock

import pandas as pd
import pytest
import requests

import weatherx.provider as provider
from weatherx.provider import daily_to_frame, validate_coordinates, validate_hourly_data

N = 4


def _hourly(**overrides):
    base = {
        "time": [f"2026-11-29T0{i}:00" for i in range(N)],
        "temperature_2m": [20, 21, 22, 23],
        "relative_humidity_2m": [80, 79, 78, 77],
        "dew_point_2m": [15, 15, 16, 16],
        "precipitation": [0, 0.5, 1.0, 0],
        "precipitation_probability": [0, 40, 60, 10],
        "rain": [0, 0.5, 1.0, 0],
        "wind_speed_10m": [5, 6, 7, 8],
        "wind_direction_10m": [180, 190, 200, 210],
        "weather_code": [0, 61, 63, 0],
        "soil_moisture_0_to_7cm": [0.2, 0.2, 0.21, 0.21],
        "soil_temperature_0cm": [19, 19, 20, 20],
        "showers": [0, 0, 0, 0],
        "wind_gusts_10m": [10, 11, 12, 13],
    }
    base.update(overrides)
    return base


def test_required_fields_and_no_dropped_columns():
    df = validate_hourly_data({"hourly": _hourly()})
    for col in ("soil_temperature_0cm", "soil_moisture_0_to_7cm", "showers",
                "wind_gusts_10m", "dew_point_2m", "weather_code"):
        assert col in df.columns, col
    assert list(df.index) == list(range(N))            # fresh RangeIndex


def test_missing_required_field_becomes_nan():
    h = _hourly()
    h.pop("soil_moisture_0_to_7cm")
    df = validate_hourly_data({"hourly": h})
    assert "soil_moisture_0_to_7cm" in df.columns
    assert bool(df["soil_moisture_0_to_7cm"].isna().all())


def test_missing_optional_field_becomes_nan():
    h = _hourly()
    h.pop("soil_temperature_0cm")                       # the original crash
    df = validate_hourly_data({"hourly": h})
    assert "soil_temperature_0cm" in df.columns
    assert bool(df["soil_temperature_0cm"].isna().all())


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        validate_hourly_data({"hourly": _hourly(temperature_2m=[1, 2])})


def test_no_hourly_raises():
    with pytest.raises(ValueError):
        validate_hourly_data({"hourly": {"time": []}})
    with pytest.raises(ValueError):
        validate_hourly_data({})


def test_validate_coordinates():
    validate_coordinates(0, 0)
    validate_coordinates(90, 180)
    with pytest.raises(ValueError):
        validate_coordinates(91, 0)
    with pytest.raises(ValueError):
        validate_coordinates(0, 181)


def test_daily_to_frame_pads_and_types():
    frame = daily_to_frame({
        "time": ["2026-11-29", "2026-11-30"],
        "temperature_2m_max": [30, 31], "temperature_2m_min": [20, 21],
        "precipitation_sum": [5, None], "precipitation_probability_max": [50, 60],
        "wind_speed_10m_max": [12, 14], "sunrise": ["06:30", "06:30"], "sunset": ["18:00", "18:00"],
    })
    assert "temperature_2m_max" in frame.columns
    assert len(frame) == 2
    # missing value handled (NaN), never crashes
    assert frame["precipitation_sum"].isna().any()


def _sample_payload() -> dict:
    return {
        "latitude": 7.25, "longitude": 5.2, "elevation": 300.0, "timezone": "Africa/Lagos",
        "current": {
            "temperature_2m": 25.0, "relative_humidity_2m": 80.0, "dew_point_2m": 22.0,
            "apparent_temperature": 26.0, "is_day": 1, "precipitation": 0.0, "rain": 0.0,
            "showers": 0, "snowfall": 0, "weather_code": 0, "cloud_cover": 20,
            "surface_pressure": 1010.0, "pressure_msl": 1010.0, "wind_speed_10m": 5.0,
            "wind_direction_10m": 200.0, "wind_gusts_10m": 8.0, "visibility": 20000.0,
            "uv_index": 6.0, "shortwave_radiation": 800.0, "et0_fao_evapotranspiration": 5.0,
            "vapour_pressure_deficit": 0.8, "soil_moisture_0_to_7cm": 0.25, "soil_temperature_0cm": 24.0,
        },
        "hourly": {
            "time": ["2026-12-01T00:00", "2026-12-01T01:00"],
            "temperature_2m": [25.0, 26.0], "relative_humidity_2m": [80.0, 79.0],
            "dew_point_2m": [22.0, 22.0], "precipitation": [0.0, 0.0],
            "precipitation_probability": [10.0, 20.0], "rain": [0.0, 0.0],
            "wind_speed_10m": [5.0, 6.0], "wind_direction_10m": [200.0, 210.0],
            "weather_code": [0, 0], "soil_moisture_0_to_7cm": [0.2, 0.21],
            "showers": [0.0, 0.0], "wind_gusts_10m": [8.0, 9.0], "soil_temperature_0cm": [24.0, 24.0],
            "shortwave_radiation": [800.0, 800.0], "et0_fao_evapotranspiration": [5.0, 5.0],
            "vapour_pressure_deficit": [0.8, 0.8], "soil_moisture_7_to_28cm": [0.3, 0.31],
            "soil_temperature_6cm": [25.0, 25.0],
        },
        "daily": {
            "time": ["2026-12-01"], "temperature_2m_max": [30.0], "temperature_2m_min": [21.0],
            "precipitation_sum": [0.0], "precipitation_probability_max": [10.0],
            "wind_speed_10m_max": [5.0], "weather_code": [0], "sunrise": ["06:30"], "sunset": ["18:00"],
            "et0_fao_evapotranspiration": [5.0], "shortwave_radiation_sum": [800.0],
        },
    }


def _rate_limited_response() -> MagicMock:
    response = MagicMock()
    response.status_code = 429
    response.raise_for_status.side_effect = requests.HTTPError("429 Too Many Requests", response=response)
    return response


def test_fetch_weather_rate_limit_switches_to_metno(monkeypatch):
    calls = {"n": 0}

    def always_limited(*args, **kwargs):
        calls["n"] += 1
        response = MagicMock()
        response.status_code = 429
        response.raise_for_status.side_effect = requests.HTTPError("429 Too Many Requests", response=response)
        return response

    monkeypatch.setattr(provider.requests, "get", always_limited)
    monkeypatch.setattr(provider.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        provider,
        "fetch_metno",
        lambda *a, **k: {"status": "success", "source": "MET Norway (fallback)", "hourly": pd.DataFrame()},
    )

    result = provider.fetch_weather(7.25, 5.2, forecast_days=1)
    assert result["status"] == "success"
    assert result["fallback"] is True
    assert result["fallback_source"] == "MET Norway (fallback)"
    # One Open-Meteo attempt only: retrying the same throttled host is wasteful.
    assert calls["n"] == 1


def test_fetch_weather_reports_unavailable_when_rate_limit_persists(monkeypatch):
    def always_limited(*args, **kwargs):
        response = MagicMock()
        response.status_code = 429
        response.raise_for_status.side_effect = requests.HTTPError("429 Too Many Requests", response=response)
        return response

    monkeypatch.setattr(provider.requests, "get", always_limited)
    monkeypatch.setattr(provider.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        provider,
        "fetch_metno",
        lambda *a, **k: {"status": "unavailable", "reason": "MET Norway down"},
    )

    result = provider.fetch_weather(7.25, 5.2, forecast_days=1)
    assert result["status"] == "unavailable"
    assert "429" in result["reason"]
    assert "MET Norway" in result["reason"]


def test_fetch_weather_primary_success_skips_fallback(monkeypatch):
    calls = {"n": 0}

    def ok_get(*args, **kwargs):
        calls["n"] += 1
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = _sample_payload()
        return response

    monkeypatch.setattr(provider.requests, "get", ok_get)
    monkeypatch.setattr(provider.time, "sleep", lambda seconds: None)

    result = provider.fetch_weather(7.25, 5.2, forecast_days=1)
    assert result["status"] == "success"
    assert result["source"] == "Open-Meteo"
    assert "fallback" not in result
    assert calls["n"] == 1


def test_fetch_weather_sends_comma_joined_field_params(monkeypatch):
    captured = {}

    def ok_get(url, params=None, **kwargs):
        captured["url"] = url
        captured["params"] = params
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = _sample_payload()
        return response

    monkeypatch.setattr(provider.requests, "get", ok_get)
    monkeypatch.setattr(provider.time, "sleep", lambda seconds: None)

    result = provider.fetch_weather(7.25, 5.2, forecast_days=1)
    assert result["status"] == "success"
    params = captured["params"]
    # Open-Meteo expects comma-joined field lists, not repeated keys.
    assert isinstance(params.get("current"), str)
    assert isinstance(params.get("hourly"), str)
    assert isinstance(params.get("daily"), str)
    assert "," in params["current"] and "," in params["hourly"] and "," in params["daily"]
    assert "temperature_2m" in params["current"] and "relative_humidity_2m" in params["current"]


def test_fetch_weather_falls_back_to_ensemble_source(monkeypatch):
    calls = {"n": 0}

    def fake_get(*args, **kwargs):
        calls["n"] += 1
        response = MagicMock()
        response.status_code = 500
        response.raise_for_status.side_effect = requests.HTTPError("500 Server Error", response=response)
        return response

    monkeypatch.setattr(provider.requests, "get", fake_get)
    monkeypatch.setattr(provider.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        provider,
        "fetch_metno",
        lambda *a, **k: {"status": "unavailable", "reason": "MET Norway down"},
    )

    def fake_ensemble(latitude, longitude, forecast_days=7):
        series = pd.Series(
            [25.0, 26.0, 0.0, 1.0],
            index=pd.MultiIndex.from_arrays(
                [
                    pd.DatetimeIndex(["2026-12-01", "2026-12-01", "2026-12-02", "2026-12-02"]),
                    pd.Index(["temperature_2m", "precipitation", "temperature_2m", "precipitation"]),
                ],
                names=["time", "variable"],
            ),
        )
        return {
            "status": "success",
            "mean": series,
            "std": None,
            "low": None,
            "high": None,
            "agreement": {"models_used": ["ecmwf_ifs025"], "n_models": 1},
        }

    monkeypatch.setattr("forecast_engine.data_fetcher.fetch_ensemble", fake_ensemble)

    result = provider.fetch_weather(7.25, 5.2, forecast_days=1)
    assert result["status"] == "success"
    assert result.get("fallback") is True
    assert result.get("fallback_source") == "Open-Meteo ensemble (fallback)"
    assert "time" in result["hourly"].columns
    assert "precipitation" in result["hourly"].columns
    assert not result["hourly"].empty
    assert {"time", "precipitation", "precipitation_probability"}.issubset(set(result["hourly"].columns))


def test_rate_limit_does_not_cascade_into_same_host_fallback(monkeypatch):
    def always_limited(*args, **kwargs):
        response = MagicMock()
        response.status_code = 429
        response.raise_for_status.side_effect = requests.HTTPError("429 Too Many Requests", response=response)
        return response

    monkeypatch.setattr(provider.requests, "get", always_limited)
    monkeypatch.setattr(provider.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        provider,
        "fetch_metno",
        lambda *a, **k: {"status": "unavailable", "reason": "MET Norway down"},
    )

    fallback_calls = {"n": 0}

    def fake_fallback(*args, **kwargs):
        fallback_calls["n"] += 1
        return {"status": "success"}

    monkeypatch.setattr(provider, "fetch_weather_ensemble_fallback", fake_fallback)

    result = provider.fetch_weather(7.25, 5.2, forecast_days=1)
    assert result["status"] == "unavailable"
    assert "429" in result["reason"]
    # A rate limit must not trigger another request to the same host.
    assert fallback_calls["n"] == 0
