"""Rainfall analysis + period stats."""

import pandas as pd

from weatherx.rainfall import analyze_rainfall, create_daily_rainfall, period_summary


def _hourly(precip, prob=None):
    n = len(precip)
    return pd.DataFrame({
        "time": pd.date_range("2026-11-29", periods=n, freq="h"),
        "precipitation": precip,
        "precipitation_probability": prob if prob is not None else [0] * n,
        "temperature_2m": [20] * n,
        "relative_humidity_2m": [70] * n,
        "wind_speed_10m": [5] * n,
        "wind_gusts_10m": [9] * n,
    })


def test_empty_returns_unavailable():
    out = analyze_rainfall(pd.DataFrame())
    assert out["status"] == "unavailable"
    assert out["total_mm"] is None


def test_create_daily_rainfall_missing_columns_returns_empty():
    # Frames without the expected series must degrade gracefully, not crash.
    assert create_daily_rainfall(pd.DataFrame({"temperature_2m": [20.0]})).empty
    assert create_daily_rainfall(pd.DataFrame()).empty
    assert create_daily_rainfall(None).empty


def test_totals_and_rain_hours():
    df = _hourly([0, 0.05, 0.5, 1.0, 0], prob=[0, 10, 50, 80, 0])
    out = analyze_rainfall(df, rain_threshold_mm=0.1)
    assert out["status"] == "success"
    assert out["total_mm"] == 1.55
    assert out["rain_hours"] == 2                     # 0.05 below threshold excluded
    assert out["maximum_probability"] == 80.0
    assert out["onset"] is not None and out["cessation"] is not None


def test_nan_and_negative_clipped():
    df = _hourly([float("nan"), -1.0, 0.2])
    out = analyze_rainfall(df, 0.1)
    assert out["total_mm"] == 0.2
    assert out["rain_hours"] == 1


def test_daily_rainfall_grouping():
    df = _hourly([1, 1, 1] * 8)                       # 24h
    daily = create_daily_rainfall(df)
    assert len(daily) >= 1
    assert "rainfall_mm" in daily.columns


def test_period_summary():
    s = period_summary(_hourly([0, 1, 0, 1]))
    assert s["n_hours"] == 4
    assert s["total_precipitation_mm"] == 2.0
    assert s["wind_gust_max_kmh"] == 9.0
