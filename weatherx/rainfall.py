"""Rainfall analysis on hourly model data."""

from __future__ import annotations

import pandas as pd


def analyze_rainfall(hourly: pd.DataFrame, rain_threshold_mm: float = 0.1) -> dict:
    """Summarise precipitation across the hourly frame.

    * ``total_mm``      total accumulation (NaN treated as 0, negatives clipped)
    * ``rain_hours``    number of hourly timesteps >= threshold
    * ``onset`` / ``cessation``  first/last rain timestep (not necessarily one event)
    * ``duration_hours`` span from first to last rain timestep inclusive
    * ``maximum_probability``    max precipitation probability, if present
    """
    empty = {
        "total_mm": None,
        "rain_hours": 0,
        "onset": None,
        "cessation": None,
        "duration_hours": 0,
        "maximum_probability": None,
        "status": "unavailable",
        "threshold_mm": rain_threshold_mm,
    }

    if hourly is None or hourly.empty or "precipitation" not in hourly.columns:
        return empty

    rainfall = hourly["precipitation"].fillna(0).clip(lower=0)
    wet = rainfall >= rain_threshold_mm
    rain_indices = hourly.index[wet].tolist()

    total = float(rainfall.sum())
    rain_hours = int(wet.sum())

    onset = None
    cessation = None
    duration = 0
    if rain_indices:
        first_index = rain_indices[0]
        last_index = rain_indices[-1]
        onset = hourly.loc[first_index, "time"]
        cessation = hourly.loc[last_index, "time"]
        duration = len(hourly.loc[first_index:last_index])

    maximum_probability = None
    if "precipitation_probability" in hourly.columns:
        valid_probability = hourly["precipitation_probability"].dropna()
        if not valid_probability.empty:
            maximum_probability = float(valid_probability.max())

    return {
        "total_mm": total,
        "rain_hours": rain_hours,
        "onset": onset,
        "cessation": cessation,
        "duration_hours": duration,
        "maximum_probability": maximum_probability,
        "status": "success",
        "threshold_mm": rain_threshold_mm,
    }


def create_daily_rainfall(hourly: pd.DataFrame) -> pd.DataFrame:
    """Aggregate hourly data into per-day totals/extrema."""
    if hourly is None or hourly.empty:
        return pd.DataFrame()

    frame = hourly.copy()
    if "time" not in frame.columns or "precipitation" not in frame.columns:
        # Missing series -> degrade gracefully instead of crashing.
        return pd.DataFrame()

    frame["date"] = frame["time"].dt.date

    aggregations: dict[str, tuple[str, str]] = {
        "rainfall_mm": ("precipitation", "sum"),
        "rain_probability_max": ("precipitation_probability", "max"),
        "temperature_max": ("temperature_2m", "max"),
        "temperature_min": ("temperature_2m", "min"),
    }

    present = {k: v for k, v in aggregations.items() if v[0] in frame.columns}
    daily = frame.groupby("date").agg(**present).reset_index()
    return daily


def period_summary(hourly: pd.DataFrame) -> dict:
    """Period statistics over the hourly frame for study/analysis."""
    summary: dict = {"n_hours": 0}
    if hourly is None or hourly.empty:
        return summary

    summary["n_hours"] = int(len(hourly))
    t = hourly.get("temperature_2m")
    if t is not None:
        summary.update(
            temperature_mean_c=_round(t.mean()),
            temperature_min_c=_round(t.min()),
            temperature_max_c=_round(t.max()),
            hours_below_freezing=int((t < 0).sum()),
        )
    p = hourly.get("precipitation")
    if p is not None:
        summary["total_precipitation_mm"] = _round(p.fillna(0).clip(lower=0).sum())
    rh = hourly.get("relative_humidity_2m")
    if rh is not None:
        summary["relative_humidity_mean_pct"] = _round(rh.mean())
    w = hourly.get("wind_speed_10m")
    if w is not None:
        summary["wind_speed_max_kmh"] = _round(w.max())
    gust = hourly.get("wind_gusts_10m")
    if gust is not None:
        summary["wind_gust_max_kmh"] = _round(gust.max())
    return summary


def _round(value, ndigits: int = 2):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if result != result else round(result, ndigits)  # result != result -> NaN
