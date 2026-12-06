"""Tests for the avwx live-observation helper (weatherx.avwx_obs).

Network access is never used: upstream calls are monkeypatched and a fake
report is built with ``avwx.Metar.from_report`` (offline parsing).
"""

from __future__ import annotations

import pytest

from weatherx import avwx_obs as ao

needs_avwx = pytest.mark.skipif(not ao._HAVE_AVWX, reason="avwx is not installed")

RAW_METAR = "METAR DNAK 261500Z 3004KT 9999 FEW015 35/19 Q1010"


@pytest.fixture(autouse=True)
def _clear_cache():
    ao.clear_live_observation_cache()
    yield
    ao.clear_live_observation_cache()


def _fake_station(**overrides):
    values = {
        "icao": "DNAK",
        "iata": "AKR",
        "name": "Akure Airport",
        "city": "Akure",
        "country": "NG",
        "latitude": 7.2467,
        "longitude": 5.3010,
        "elevation_m": 335,
    }
    values.update(overrides)

    class Station:
        pass

    station = Station()
    for key, value in values.items():
        setattr(station, key, value)
    return station


def _fake_success_result():
    return {
        "status": "success",
        "reason": None,
        "source": "avwx (aviationweather.gov)",
        "fetched_at": "2026-12-06T12:00:00+00:00",
        "station": {"icao": "DNAK", "name": "Akure Airport", "distance_km": 10.6},
        "observation": {
            "raw": RAW_METAR,
            "temperature_c": 35.0,
            "dewpoint_c": 19.0,
            "relative_humidity_pct": 39.0,
            "wind_speed_kmh": 7.4,
            "wind_direction_deg": 300.0,
            "pressure_hpa": 1010.0,
            "observed_at": "2026-11-26T15:00:00+00:00",
            "observed_age_minutes": 30.0,
            "stale": False,
        },
        "taf": None,
    }


def test_invalid_coordinates_are_unavailable():
    result = ao.fetch_live_observation("north", None)
    assert result["status"] == "unavailable"
    assert "invalid coordinates" in result["reason"]


def test_bad_latitude_range_is_unavailable():
    result = ao.fetch_live_observation(120.0, 5.0)
    assert result["status"] == "unavailable"


def test_missing_avwx_is_reported(monkeypatch):
    monkeypatch.setattr(ao, "_HAVE_AVWX", False)
    result = ao.fetch_live_observation(7.25, 5.2, force=True)
    assert result["status"] == "unavailable"
    assert "avwx" in result["reason"]


def test_nearest_station_failure_does_not_raise(monkeypatch):
    def boom(*args, **kwargs):
        raise TimeoutError("upstream timed out")

    monkeypatch.setattr(ao, "_nearest_station", boom)
    result = ao.fetch_live_observation(7.25, 5.2, force=True)
    assert result["status"] == "unavailable"
    assert "TimeoutError" in result["reason"]


def test_station_too_far_is_unavailable(monkeypatch):
    info = {"station": _fake_station(), "kilometers": ao.MAX_STATION_DISTANCE_KM + 50.0}
    monkeypatch.setattr(ao, "_nearest_station", lambda *a, **k: info)
    result = ao.fetch_live_observation(7.25, 5.2, force=True)
    assert result["status"] == "unavailable"
    assert "away" in result["reason"]


@needs_avwx
def test_metar_normalisation_units_and_humidity():
    from avwx import Metar

    report = Metar.from_report(RAW_METAR)
    observation = ao._observation_from_metar(report)

    assert observation["temperature_c"] == pytest.approx(35.0)
    assert observation["dewpoint_c"] == pytest.approx(19.0)
    # avwx exposes RH as a 0-1 fraction; the helper must convert to percent.
    assert observation["relative_humidity_pct"] == pytest.approx(39.0, abs=1.0)
    assert observation["wind_speed_kmh"] == pytest.approx(4 * 1.852, abs=0.1)
    assert observation["pressure_hpa"] == pytest.approx(1010.0, abs=0.5)
    assert observation["visibility_km"] == pytest.approx(9.999, abs=0.01)
    assert observation["clouds"][0]["base_ft"] == 1500
    assert observation["raw"] == RAW_METAR


@needs_avwx
def test_imperial_metar_is_converted_to_metric():
    from avwx import Metar

    report = Metar.from_report(
        "METAR KJFK 261451Z 24010G18KT 10SM -RA BKN020 12/04 A2992"
    )
    observation = ao._observation_from_metar(report)
    assert observation["pressure_hpa"] == pytest.approx(29.92 * 33.8639, abs=0.5)
    assert observation["visibility_km"] == pytest.approx(16.093, abs=0.05)
    assert observation["wind_speed_kmh"] == pytest.approx(18.52, abs=0.1)
    assert observation["wind_gust_kmh"] == pytest.approx(33.336, abs=0.1)
    assert observation["conditions"] == ["Light Rain"]


def test_cache_hit_and_force_refresh(monkeypatch):
    calls = {"n": 0}

    def fake_build(lat, lon, include_taf):
        calls["n"] += 1
        return _fake_success_result()

    monkeypatch.setattr(ao, "_build_observation", fake_build)
    first = ao.fetch_live_observation(7.25, 5.2)
    second = ao.fetch_live_observation(7.25, 5.2)
    assert first["status"] == "success"
    assert second["cache"]["hit"] is True
    assert calls["n"] == 1

    ao.fetch_live_observation(7.25, 5.2, force=True)
    assert calls["n"] == 2


def test_failure_is_cached_briefly(monkeypatch):
    calls = {"n": 0}

    def fake_build(lat, lon, include_taf):
        calls["n"] += 1
        return ao._unavailable("station offline")

    monkeypatch.setattr(ao, "_build_observation", fake_build)
    first = ao.fetch_live_observation(1.0, 2.0)
    second = ao.fetch_live_observation(1.0, 2.0)
    assert first["status"] == "unavailable"
    assert second["cache"]["hit"] is True
    assert second["cache"]["ttl_seconds"] == ao.FAILURE_TTL_SECONDS
    assert calls["n"] == 1


def test_observation_summary_success_and_failure():
    summary = ao.observation_summary(_fake_success_result())
    assert "DNAK" in summary
    assert "35" in summary

    failure = ao.observation_summary({"status": "unavailable", "reason": "station offline"})
    assert "unavailable" in failure.lower()
    assert "station offline" in failure


def test_observation_as_metar_adapter():
    metar = ao.observation_as_metar(_fake_success_result())
    assert metar["status"] == "success"
    assert metar["station"] == "DNAK"
    assert metar["temperature_c"] == 35.0
    assert metar["dew_point_c"] == 19.0
    assert metar["pressure_hpa"] == 1010.0
    assert metar["distance_km"] == 10.6
    assert metar["raw"] == RAW_METAR

    missing = ao.observation_as_metar({"status": "unavailable", "reason": "offline"})
    assert missing["status"] == "unavailable"
    assert missing["reason"] == "offline"

    assert ao.observation_as_metar(None)["status"] == "unavailable"
