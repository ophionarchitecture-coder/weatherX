"""Tests for the forecast_engine package (no live network calls)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from forecast_engine import calibrator, charts, data_fetcher, narrator, pipeline, storage


# --------------------------------------------------------------------
# Data ingestion parsing
# --------------------------------------------------------------------
def test_haversine_known_distance():
    # Lagos (6.577, 3.321) to Accra (5.605, -0.167) is roughly 400 km.
    distance = data_fetcher.haversine_km(6.577, 3.321, 5.605, -0.167)
    assert 380 < distance < 420


def test_parse_ensemble_payload_builds_mean_and_spread():
    times = ["2026-12-01T00:00", "2026-12-01T01:00"]
    payload = {
        "hourly": {
            "time": times,
            "temperature_2m_ecmwf_ifs025": [24.0, 25.0],
            "temperature_2m_gfs_seamless": [26.0, 27.0],
            "temperature_2m_icon_seamless": [25.0, 26.0],
            "precipitation_ecmwf_ifs025": [0.0, 0.0],
            "precipitation_gfs_seamless": [1.0, 0.0],
            "precipitation_icon_seamless": [0.5, 0.0],
        }
    }
    parsed = data_fetcher.parse_ensemble_payload(payload)
    assert set(parsed["models"]) == {"ecmwf_ifs025", "gfs_seamless", "icon_seamless"}
    assert parsed["mean"]["temperature_2m"].iloc[0] == pytest.approx(25.0)
    assert parsed["low"]["temperature_2m"].iloc[0] == pytest.approx(24.0)
    assert parsed["high"]["temperature_2m"].iloc[0] == pytest.approx(26.0)
    assert parsed["agreement"]["n_models"] == 3
    assert parsed["agreement"]["temperature_spread_mean_c"] == pytest.approx(0.82, abs=0.02)


def test_parse_climatology_normals_and_exact_history():
    payload = {
        "daily": {
            "time": [
                "2019-12-01", "2020-12-01", "2021-12-01", "2021-07-01",
            ],
            "temperature_2m_max": [30.0, 32.0, 31.0, 29.0],
            "temperature_2m_min": [20.0, 21.0, 22.0, 19.0],
            "precipitation_sum": [0.0, 4.0, 2.0, 8.0],
        }
    }
    parsed = data_fetcher.parse_climatology(payload, date(2026, 12, 1), half_window=3)
    assert parsed["status"] == "success"
    assert parsed["normals"]["years"] == 3
    assert parsed["normals"]["tmax_mean"] == pytest.approx(31.0)
    assert len(parsed["history"]) == 3
    assert {row["year"] for row in parsed["history"]} == {2019, 2020, 2021}


def test_parse_metar_picks_nearest_station():
    rows = [
        {"icaoId": "FAR", "lat": 0.0, "lon": 0.0, "temp": 10, "dewp": 5, "altim": 1010},
        {"icaoId": "NEAR", "lat": 7.26, "lon": 5.21, "temp": 28, "dewp": 24, "altim": 1009,
         "reportTime": "2026-12-01T00:00:00Z"},
    ]
    parsed = data_fetcher.parse_metar_rows(rows, 7.25, 5.20)
    assert parsed["station"] == "NEAR"
    assert parsed["distance_km"] < 5
    assert parsed["temperature_c"] == 28.0


def test_parse_training_frames_merges_on_time():
    model = pd.DataFrame({
        "time": pd.to_datetime(["2026-11-01T00:00", "2026-11-01T01:00"]),
        "temperature_2m": [24.0, 25.0],
    })
    truth = pd.DataFrame({
        "time": pd.to_datetime(["2026-11-01T00:00", "2026-11-01T01:00"]),
        "temperature_2m": [26.0, 27.0],
    })
    merged = data_fetcher.parse_training_frames(model, truth)
    assert list(merged.columns) == ["time", "temperature_2m_model", "temperature_2m_obs"]
    assert len(merged) == 2


# --------------------------------------------------------------------
# Calibrator
# --------------------------------------------------------------------
def _synthetic_pairs(rows: int = 240, bias: float = 3.0) -> pd.DataFrame:
    times = pd.date_range("2026-01-01", periods=rows, freq="h")
    base = 22 + 6 * np.sin(2 * np.pi * np.arange(rows) / 24)
    return pd.DataFrame({
        "time": times,
        "temperature_2m_model": base,
        "temperature_2m_obs": base + bias,
        "relative_humidity_2m_model": np.full(rows, 70.0),
        "dew_point_2m_model": base - 8,
        "surface_pressure_model": np.full(rows, 1010.0),
        "wind_speed_10m_model": np.full(rows, 12.0),
    })


def test_train_calibrator_corrects_systematic_bias():
    bundle = calibrator.train_calibrator(_synthetic_pairs(), 7.25, 5.2)
    assert bundle is not None
    metrics = bundle["metrics"]
    assert metrics["corrected_mae"] < metrics["raw_mae"]
    assert metrics["corrected_mae"] < 1.5


def test_predict_temperature_is_bounded():
    bundle = calibrator.train_calibrator(_synthetic_pairs(), 7.25, 5.2)
    frame = pd.DataFrame({
        "time": pd.date_range("2026-12-01", periods=5, freq="h"),
        "temperature_2m_model": [20.0, 21.0, 22.0, 23.0, 24.0],
        "relative_humidity_2m_model": [60.0] * 5,
        "dew_point_2m_model": [14.0] * 5,
        "surface_pressure_model": [1010.0] * 5,
        "wind_speed_10m_model": [10.0] * 5,
    })
    predicted = calibrator.predict_temperature(bundle, frame, 7.25, 5.2)
    assert len(predicted) == 5
    assert np.all(np.isfinite(predicted))
    assert np.all(predicted <= np.array(frame["temperature_2m_model"]) + 20.0 + 1e-6)
    assert np.all(predicted >= np.array(frame["temperature_2m_model"]) - 20.0 - 1e-6)


def test_residual_nudge_exponential_decay():
    assert calibrator.residual_nudge(28.0, 25.0, 0.0) == pytest.approx(3.0)
    assert calibrator.residual_nudge(28.0, 25.0, 3.0) == pytest.approx(3.0 / np.e)
    assert calibrator.residual_nudge(28.0, 25.0, -1.0) == 0.0
    assert calibrator.residual_nudge(None, 25.0, 0.0) == 0.0


def test_apply_nowcast_is_bounded_and_stops_after_horizon():
    times = pd.date_range("2026-12-01T00:00", periods=10, freq="h")
    values = np.full(10, 25.0)
    corrected = calibrator.apply_nowcast(values, times, observed_now=40.0, model_now=25.0)
    assert corrected[0] == pytest.approx(33.0)  # residual clipped to +8
    assert corrected[7] == pytest.approx(25.0)  # beyond 6 h
    assert np.all(corrected <= 33.0 + 1e-6)


def test_climatology_offset_is_bounded():
    assert calibrator.climatology_offset(25.0, 28.0) == pytest.approx(3.0)
    assert calibrator.climatology_offset(25.0, 40.0) == pytest.approx(5.0)
    assert calibrator.climatology_offset(None, 28.0) == 0.0


def test_model_persistence_roundtrip(tmp_path):
    bundle = calibrator.train_calibrator(_synthetic_pairs(), 7.25, 5.2)
    path = calibrator.save_bundle(bundle, tmp_path / "model.pkl")
    loaded = calibrator.load_bundle(path)
    assert loaded is not None
    assert loaded["kind"] == bundle["kind"]


# --------------------------------------------------------------------
# Storage / verification
# --------------------------------------------------------------------
def test_storage_roundtrip_and_scoreboard(tmp_path):
    db = tmp_path / "history.db"
    written = storage.record_forecast_runs(
        7.25, 5.2,
        ["2026-12-01T00:00", "2026-12-01T01:00"],
        [20.0, 21.0], [21.0, 22.0],
        db_path=db,
    )
    assert written == 2
    storage.record_observation(
        7.25, 5.2, "2026-12-01T00:00", station="DNMM",
        temperature_c=22.0, db_path=db,
    )
    board = storage.live_scoreboard(7.25, 5.2, db_path=db)
    assert board["status"] == "ok"
    assert board["n"] == 1
    assert board["raw"]["mae"] == pytest.approx(2.0)
    assert board["corrected"]["mae"] == pytest.approx(1.0)


def test_storage_deduplicates_rapid_reruns(tmp_path):
    db = tmp_path / "history.db"
    first = storage.record_forecast_runs(
        7.25, 5.2, ["2026-12-01T00:00"], [20.0], [21.0], db_path=db
    )
    second = storage.record_forecast_runs(
        7.25, 5.2, ["2026-12-01T00:00"], [20.0], [21.0], db_path=db
    )
    assert first == 1
    assert second == 0


# --------------------------------------------------------------------
# Narrator
# --------------------------------------------------------------------
def test_dew_point_comfort_translations():
    assert narrator.dew_point_comfort(6.0)["label"] == "Crisp & dry"
    assert narrator.dew_point_comfort(23.4, 88)["level"] == "oppressive"
    assert "sweat" in narrator.dew_point_comfort(23.4, 88)["detail"].lower()


def test_agri_badges_flag_fungal_risk():
    badges = narrator.agri_badges(vpd_kpa=0.3, rh=90, leaf_wetness_hours=10)
    labels = " ".join(badge["badge"] for badge in badges).lower()
    assert "fungal" in labels
    assert "leaf wetness" in labels


def test_best_windows_avoids_rain():
    times = pd.date_range("2026-12-01T06:00", periods=48, freq="h")
    rain = np.zeros(48)
    rain[10:14] = 3.0
    hourly = pd.DataFrame({
        "time": times,
        "temperature_2m": np.full(48, 24.0),
        "relative_humidity_2m": np.full(48, 60.0),
        "wind_speed_10m": np.full(48, 10.0),
        "precipitation": rain,
        "shortwave_radiation": np.full(48, 500.0),
    })
    windows = narrator.best_windows(hourly)
    assert windows["status"] == "success"
    assert windows["outdoor"] is not None
    start = pd.Timestamp(windows["outdoor"]["start"])
    assert not (times[10] <= start <= times[13])


def test_this_day_in_history_reports_anomaly():
    result = narrator.this_day_in_history(
        forecast_high=30.0, forecast_low=22.0, forecast_rain=0.0,
        normals={"tmax_mean": 27.0, "tmin_mean": 21.0, "precip_mean": 2.5, "years": 20},
        history=[
            {"year": 2020, "tmax": 29.0, "tmin": 20.0, "precip": 0.0},
            {"year": 2021, "tmax": 26.0, "tmin": 21.0, "precip": 6.0},
        ],
        target=date(2026, 12, 1),
    )
    assert result["lines"]
    assert "warmer" in result["lines"][0]
    assert result["percentile"] == 100.0


def test_weather_story_uses_wind_and_moisture():
    story = narrator.weather_story(
        {"temperature_2m": 25.0, "dew_point_2m": 24.0, "relative_humidity_2m": 95,
         "wind_speed_10m": 18.0, "wind_direction_10m": 231.0},
        hourly=None,
        convective=pd.DataFrame({"cape": [1200.0]}),
    )
    assert "SW" in story or "south" in story.lower()
    assert "saturated" in story.lower() or "moist" in story.lower()


# --------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------
def test_rainfall_figure_builds():
    if not charts.PLOTLY_AVAILABLE:
        pytest.skip("plotly not installed")
    hourly = pd.DataFrame({
        "time": pd.date_range("2026-12-01", periods=24, freq="h"),
        "precipitation": np.linspace(0, 2, 24),
    })
    figure = charts.rainfall_outlook_figure(hourly)
    assert figure is not None
    assert len(figure.data) >= 2


# --------------------------------------------------------------------
# Pipeline (offline fallback)
# --------------------------------------------------------------------
def test_pipeline_offline_uses_single_model_baseline():
    times = pd.date_range("2026-12-01", periods=24, freq="h")
    base = pd.DataFrame({
        "time": times,
        "temperature_2m": np.linspace(20, 30, 24),
        "relative_humidity_2m": np.full(24, 70.0),
        "dew_point_2m": np.linspace(15, 20, 24),
        "precipitation": np.zeros(24),
        "surface_pressure": np.full(24, 1010.0),
        "wind_speed_10m": np.full(24, 10.0),
        "wind_direction_10m": np.full(24, 200.0),
    })
    result = pipeline.build_hybrid_forecast(
        7.25, 5.2, forecast_days=1, base_hourly=base,
        use_network=False, use_ml=False, record=False,
    )
    assert result["status"] == "success"
    assert result["provenance"]["badge"] == "Single-Model Baseline"
    assert {"temperature_2m_raw", "temperature_2m", "precipitation"} <= set(result["hybrid"].columns)
    assert len(result["daily"]) == 1
    assert result["hybrid"]["temperature_2m"].between(-70, 60).all()
