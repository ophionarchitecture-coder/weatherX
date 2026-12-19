"""Tests for the MET Norway fallback parser and fetcher (no network)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from weatherx import metno


def _iso(hours_from_now: float) -> str:
    stamp = datetime(2026, 12, 6, 12, tzinfo=timezone.utc) + timedelta(hours=hours_from_now)
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def _payload() -> dict:
    def step(offset: float, symbol: str, precip: float, temp: float) -> dict:
        return {
            "time": _iso(offset),
            "data": {
                "instant": {
                    "details": {
                        "air_temperature": temp,
                        "apparent_air_temperature": temp - 1,
                        "relative_humidity": 70,
                        "dew_point_temperature": temp - 5,
                        "air_pressure_at_sea_level": 1012.0,
                        "cloud_area_fraction": 40.0,
                        "wind_speed": 3.0,
                        "wind_from_direction": 180.0,
                        "ultraviolet_index_clear_sky": 4.0,
                    }
                },
                "next_1_hours": {
                    "summary": {"symbol_code": symbol},
                    "details": {"precipitation_amount": precip},
                },
            },
        }

    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [5.2058, 7.2571, 351.0]},
        "properties": {
            "meta": {"updated_at": _iso(0)},
            "timeseries": [
                step(0, "partlycloudy_day", 0.0, 25.0),
                step(1, "rain", 2.0, 26.0),
                step(2, "clearsky_night", 0.0, 24.0),
            ],
        },
    }


def test_symbol_translation():
    assert metno.wmo_from_symbol("clearsky_day") == 0
    assert metno.wmo_from_symbol("partlycloudy_night") == 2
    assert metno.wmo_from_symbol("heavyrainandthunder") == 95
    assert metno.wmo_from_symbol("unknown_symbol") is None
    assert metno.wmo_from_symbol(None) is None


def test_day_flag_from_symbol():
    assert metno.day_flag_from_symbol("clearsky_day") == 1
    assert metno.day_flag_from_symbol("clearsky_night") == 0
    assert metno.day_flag_from_symbol("clearsky") is None


def test_parse_locationforecast_builds_hourly_and_daily():
    result = metno.parse_locationforecast(_payload(), forecast_days=2)
    assert result is not None
    hourly = result["hourly"]
    assert not hourly.empty
    assert "time" in hourly.columns
    for column in metno._HOURLY_COLUMNS:
        assert column in hourly.columns

    # Wind is converted from m/s to km/h.
    assert float(hourly["wind_speed_10m"].iloc[0]) == pytest.approx(10.8)

    # Precipitation totals are preserved when spread across the hour.
    assert float(hourly["precipitation"].iloc[0]) == pytest.approx(0.0)
    assert float(hourly["precipitation"].iloc[1]) == pytest.approx(2.0)

    # Current conditions come from the first published step.
    current = result["current"]
    assert current["temperature_2m"] == 25.0
    assert current["weather_code"] == 2
    assert current["cloud_cover"] == 40.0

    # Surface pressure is reduced from MSL for the station elevation.
    assert current["pressure_msl"] == 1012.0
    assert current["surface_pressure"] == pytest.approx(970.6, abs=1.0)

    assert result["daily_frame"].shape[0] >= 1
    assert "temperature_2m_max" in result["daily_frame"].columns


def test_fetch_metno_never_raises_and_caches(monkeypatch):
    calls = {"n": 0}

    class FakeResponse:
        status_code = 200

        def json(self):
            return _payload()

    def fake_get(url, **kwargs):
        calls["n"] += 1
        return FakeResponse()

    metno.reset_cache()
    monkeypatch.setattr(metno, "polite_get", fake_get)

    first = metno.fetch_metno(7.25, 5.2, forecast_days=2)
    second = metno.fetch_metno(7.25, 5.2, forecast_days=2)

    assert first["status"] == "success"
    assert second["status"] == "success"
    assert second["cache"]["hit"] is True
    assert calls["n"] == 1


def test_fetch_metno_handles_bad_input_and_http_errors(monkeypatch):
    assert metno.fetch_metno("north", None)["status"] == "unavailable"

    class Broken:
        status_code = 503

    metno.reset_cache()
    monkeypatch.setattr(metno, "polite_get", lambda *a, **k: Broken())
    result = metno.fetch_metno(7.25, 5.2, forecast_days=1)
    assert result["status"] == "unavailable"
    assert "503" in result["reason"]
