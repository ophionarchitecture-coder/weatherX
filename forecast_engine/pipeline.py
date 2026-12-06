"""OPHION hybrid forecast pipeline.

Combines four layers, in order:

1. **Multi-model ensemble** (ECMWF / GFS / ICON) → baseline + spread.
2. **Historical reanalysis climatology** → seasonal bias correction.
3. **Optional ML calibration** (cached per location) → MOS correction.
4. **Real-time METAR residual nudging** → short-range nowcast.

Every layer is optional and defensive: a timeout in one source never
breaks the app, and the provenance badge always states which layers
actually contributed.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import calibrator, data_fetcher, storage

HYBRID_COLUMNS = [
    "time",
    "temperature_2m_raw",
    "temperature_2m",
    "dew_point_2m_raw",
    "dew_point_2m",
    "surface_pressure_raw",
    "surface_pressure",
    "precipitation",
    "precipitation_low",
    "precipitation_high",
]


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number


def _empty(reason: str) -> dict:
    return {
        "status": "unavailable",
        "reason": reason,
        "hybrid": pd.DataFrame(),
        "ensemble": None,
        "climatology": None,
        "metar": None,
        "convective": None,
        "calibration": None,
        "nowcast": None,
        "provenance": {"badge": "Unavailable", "layers": []},
        "scoreboard": {"status": "insufficient", "n": 0},
    }


def _metar_failed(metar: dict | None) -> bool:
    return not metar or metar.get("status") != "success"


def _avwx_metar_fallback(latitude: float, longitude: float) -> dict | None:
    """Last-resort METAR for residual nudging, decoded by avwx.

    The primary fetcher uses aviationweather.gov's bbox endpoint; avwx resolves
    the nearest *reporting* station and fetches by ICAO.  When one endpoint is
    rate-limited the other can still succeed.  Any failure returns ``None`` so
    the hybrid simply proceeds without station nudging.
    """
    try:
        from weatherx.avwx_obs import fetch_live_observation, observation_as_metar
    except Exception:
        return None
    try:
        result = fetch_live_observation(latitude, longitude)
        metar = observation_as_metar(result)
    except Exception:
        return None
    return metar if metar.get("status") == "success" else None


def _base_frame(
    ensemble: dict | None, base_hourly: pd.DataFrame | None
) -> pd.DataFrame:
    """Ensemble mean → tidy frame, with single-model fallback."""
    if ensemble and ensemble.get("status") == "success":
        mean = ensemble.get("mean")
        if mean is not None and not mean.empty:
            frame = mean.reset_index()
            frame = frame.rename(columns={"index": "time"})
            if "time" not in frame.columns:
                frame.insert(0, "time", mean.index)
            return frame.reset_index(drop=True)

    if base_hourly is not None and not base_hourly.empty:
        frame = base_hourly.copy().reset_index(drop=True)
        keep = [
            c for c in (
                "time", "temperature_2m", "relative_humidity_2m", "dew_point_2m",
                "precipitation", "surface_pressure", "pressure_msl",
                "wind_speed_10m", "wind_direction_10m",
            ) if c in frame.columns
        ]
        return frame[keep]
    return pd.DataFrame()


def _ensure_column(frame: pd.DataFrame, name: str, fallback: str | None = None) -> pd.Series:
    if name in frame.columns:
        return pd.to_numeric(frame[name], errors="coerce")
    if fallback and fallback in frame.columns:
        return pd.to_numeric(frame[fallback], errors="coerce")
    return pd.Series([np.nan] * len(frame))


def _seasonal_correction(
    hybrid: pd.DataFrame, climatology: dict | None
) -> tuple[pd.Series, dict]:
    """Apply a bounded daily max/min bias from reanalysis normals."""
    offsets = pd.Series(0.0, index=hybrid.index)
    info = {"applied": False, "mean_offset_c": 0.0, "days": 0}
    if not climatology or climatology.get("status") != "success":
        return offsets, info

    normals = climatology.get("normals") or {}
    tmax_normal = _num(normals.get("tmax_mean"))
    tmin_normal = _num(normals.get("tmin_mean"))
    if tmax_normal is None and tmin_normal is None:
        return offsets, info

    times = pd.to_datetime(hybrid["time"], errors="coerce")
    dates = times.dt.date
    applied = []
    for day, group in hybrid.groupby(dates):
        values = pd.to_numeric(group["temperature_2m_raw"], errors="coerce")
        if values.dropna().empty:
            continue
        day_max, day_min = values.max(), values.min()
        day_offsets = []
        if tmax_normal is not None:
            day_offsets.append(calibrator.climatology_offset(day_max, tmax_normal))
        if tmin_normal is not None:
            day_offsets.append(calibrator.climatology_offset(day_min, tmin_normal))
        offset = float(np.mean(day_offsets)) if day_offsets else 0.0
        offsets.loc[group.index] = offset
        applied.append(offset)

    if applied:
        info = {
            "applied": True,
            "mean_offset_c": round(float(np.mean(applied)), 2),
            "days": len(applied),
        }
    return offsets, info


def _model_frame(hybrid: pd.DataFrame) -> pd.DataFrame:
    """Rename raw columns to the calibrator's ``_model`` convention."""
    frame = pd.DataFrame({
        "time": hybrid["time"],
        "temperature_2m_model": hybrid["temperature_2m_raw"],
        "relative_humidity_2m_model": hybrid.get("relative_humidity_2m"),
        "dew_point_2m_model": hybrid["dew_point_2m_raw"],
        "surface_pressure_model": hybrid["surface_pressure_raw"],
        "wind_speed_10m_model": hybrid.get("wind_speed_10m"),
    })
    return frame


def _nearest_index(times: pd.Series, when: Any) -> int | None:
    stamps = pd.to_datetime(times, errors="coerce")
    if getattr(stamps.dt, "tz", None) is not None:
        stamps = stamps.dt.tz_convert("UTC").dt.tz_localize(None)
    target = pd.to_datetime(when, errors="coerce")
    if pd.isna(target) or stamps.dropna().empty:
        return None
    if getattr(target, "tzinfo", None) is not None:
        target = target.tz_convert("UTC").tz_localize(None)
    delta = (stamps - target).abs()
    return int(delta.idxmin())


def build_hybrid_forecast(
    latitude: float,
    longitude: float,
    forecast_days: int = 7,
    base_hourly: pd.DataFrame | None = None,
    base_current: dict | None = None,
    use_network: bool = True,
    use_ml: bool | None = None,
    train_ml: bool = False,
    models_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    record: bool = True,
) -> dict:
    """Build the OPHION corrected forecast for one point."""
    ensemble = data_fetcher.fetch_ensemble(latitude, longitude, forecast_days) if use_network else None
    climatology = data_fetcher.fetch_climatology(latitude, longitude) if use_network else None
    metar = data_fetcher.fetch_nearest_metar(latitude, longitude) if use_network else None
    if use_network and _metar_failed(metar):
        metar = _avwx_metar_fallback(latitude, longitude) or metar
    convective = data_fetcher.fetch_convective(latitude, longitude, min(3, forecast_days)) if use_network else None

    base = _base_frame(ensemble, base_hourly)
    if base.empty or "time" not in base.columns:
        return _empty("No model baseline was available for this location.")

    hybrid = pd.DataFrame({
        "time": pd.to_datetime(base["time"], errors="coerce"),
        "temperature_2m_raw": _ensure_column(base, "temperature_2m"),
        "dew_point_2m_raw": _ensure_column(base, "dew_point_2m"),
        "surface_pressure_raw": _ensure_column(base, "surface_pressure", "pressure_msl"),
        "relative_humidity_2m": _ensure_column(base, "relative_humidity_2m"),
        "wind_speed_10m": _ensure_column(base, "wind_speed_10m"),
        "precipitation": _ensure_column(base, "precipitation").fillna(0).clip(lower=0),
        "wind_direction_10m": _ensure_column(base, "wind_direction_10m"),
    })
    hybrid = hybrid.dropna(subset=["time"]).reset_index(drop=True)

    if ensemble and ensemble.get("low") is not None and not ensemble["low"].empty:
        low = ensemble["low"].get("precipitation")
        high = ensemble["high"].get("precipitation")
        if low is not None and high is not None:
            hybrid["precipitation_low"] = low.reindex(pd.DatetimeIndex(hybrid["time"])).ffill().to_numpy()
            hybrid["precipitation_high"] = high.reindex(pd.DatetimeIndex(hybrid["time"])).ffill().to_numpy()
    if "precipitation_low" not in hybrid.columns:
        hybrid["precipitation_low"] = hybrid["precipitation"]
    if "precipitation_high" not in hybrid.columns:
        hybrid["precipitation_high"] = hybrid["precipitation"]

    layers: list[str] = []
    if ensemble and ensemble.get("status") == "success":
        layers.append("Multi-model ensemble (ECMWF/GFS/ICON)")
    else:
        layers.append("Single-model baseline (Open-Meteo)")

    # 1) Climatology bias correction.
    seasonal_offsets, seasonal_info = _seasonal_correction(hybrid, climatology)
    corrected_temp = hybrid["temperature_2m_raw"] + seasonal_offsets
    if seasonal_info["applied"]:
        layers.append("Reanalysis climatology bias correction")

    # 2) ML calibration (cached per location, optional).
    calibration_info = None
    bundle = None
    if use_ml is not False:
        pairs = None
        if train_ml:
            pair_result = data_fetcher.fetch_training_pairs(latitude, longitude)
            pairs = pair_result.get("frame") if pair_result.get("status") == "success" else None
        bundle = calibrator.load_or_train(
            latitude, longitude, pairs=pairs, models_dir=models_dir, train=train_ml
        )
        if bundle is not None:
            predicted = calibrator.predict_temperature(
                bundle, _model_frame(hybrid), latitude, longitude
            )
            if predicted.size == len(hybrid):
                corrected_temp = pd.Series(predicted, index=hybrid.index)
                calibration_info = {
                    "kind": bundle.get("kind"),
                    "metrics": bundle.get("metrics"),
                    "trained_at": bundle.get("trained_at"),
                    "n": bundle.get("n"),
                }
                layers.append("ML bias correction (local MOS model)")

    hybrid["temperature_2m"] = corrected_temp
    hybrid["dew_point_2m"] = hybrid["dew_point_2m_raw"]
    hybrid["surface_pressure"] = hybrid["surface_pressure_raw"]

    # 3) Real-time residual nudging.
    nowcast_info = None
    if metar and metar.get("status") == "success":
        offset = pd.Timedelta(seconds=(ensemble or {}).get("utc_offset_seconds") or 0)
        anchor_time = metar.get("observed_at")
        try:
            anchor = pd.to_datetime(anchor_time, utc=True).tz_convert(None) + offset
        except (TypeError, ValueError):
            anchor = pd.to_datetime(anchor_time)
        index = _nearest_index(hybrid["time"], anchor)
        if index is not None:
            residuals = {}
            for column, observed in (
                ("temperature_2m", metar.get("temperature_c")),
                ("dew_point_2m", metar.get("dew_point_c")),
                ("surface_pressure", metar.get("pressure_hpa")),
            ):
                raw_column = f"{column}_raw"
                model_now = _num(hybrid.loc[index, raw_column])
                if observed is None or model_now is None:
                    continue
                residuals[column] = round(float(observed) - model_now, 2)
                hybrid[column] = calibrator.apply_nowcast(
                    hybrid[column].to_numpy(dtype=float),
                    hybrid["time"],
                    float(observed),
                    model_now,
                    now=anchor,
                )
            if residuals:
                nowcast_info = {
                    "station": metar.get("station"),
                    "distance_km": metar.get("distance_km"),
                    "age_minutes": metar.get("age_minutes"),
                    "residuals": residuals,
                }
                layers.append(f"Live station nudging ({metar.get('station')})")

    # Bound everything to physically sensible ranges.
    hybrid["temperature_2m"] = pd.to_numeric(hybrid["temperature_2m"], errors="coerce").clip(-70, 60)
    hybrid["dew_point_2m"] = pd.to_numeric(hybrid["dew_point_2m"], errors="coerce").clip(-80, 40)
    hybrid["surface_pressure"] = pd.to_numeric(hybrid["surface_pressure"], errors="coerce").clip(500, 1100)

    badge = _badge(metar, calibration_info, ensemble)
    provenance = {
        "badge": badge,
        "layers": layers,
        "ensemble_models": (ensemble or {}).get("agreement", {}).get("models_used", []),
        "station": (metar or {}).get("station"),
        "calibration": calibration_info,
        "seasonal": seasonal_info,
    }

    # 4) Persist + verify (best effort; never breaks the UI).
    if record:
        try:
            storage.record_forecast_runs(
                latitude, longitude,
                hybrid["time"].astype(str), hybrid["temperature_2m_raw"], hybrid["temperature_2m"],
                source=badge, db_path=db_path,
            )
            if metar and metar.get("status") == "success" and metar.get("temperature_c") is not None:
                storage.record_observation(
                    latitude, longitude, metar.get("observed_at"),
                    station=metar.get("station"),
                    temperature_c=metar.get("temperature_c"),
                    dew_point_c=metar.get("dew_point_c"),
                    pressure_hpa=metar.get("pressure_hpa"),
                    wind_speed_kmh=metar.get("wind_speed_kmh"),
                    wind_direction_deg=metar.get("wind_direction_deg"),
                    raw=metar.get("raw"), db_path=db_path,
                )
        except Exception:  # pragma: no cover - storage is best effort
            pass

    try:
        scoreboard = storage.live_scoreboard(latitude, longitude, db_path=db_path)
    except Exception:  # pragma: no cover
        scoreboard = {"status": "insufficient", "n": 0}

    return {
        "status": "success",
        "latitude": latitude,
        "longitude": longitude,
        "forecast_days": int(forecast_days),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "hybrid": hybrid,
        "daily": _daily_summary(hybrid),
        "ensemble": ensemble,
        "climatology": climatology,
        "metar": metar,
        "convective": convective,
        "calibration": calibration_info,
        "nowcast": nowcast_info,
        "seasonal": seasonal_info,
        "provenance": provenance,
        "scoreboard": scoreboard,
        "current": _current_row(hybrid, base_current),
    }


def _badge(metar: dict | None, calibration: dict | None, ensemble: dict | None) -> str:
    if metar and metar.get("status") == "success" and calibration:
        return "Live Station Nudged · ML-Calibrated"
    if metar and metar.get("status") == "success":
        return "Live Station Nudged · Multi-Model"
    if calibration:
        return "ML-Calibrated · Multi-Model"
    if ensemble and ensemble.get("status") == "success":
        return "Multi-Model Ensemble"
    return "Single-Model Baseline"


def _daily_summary(hybrid: pd.DataFrame) -> pd.DataFrame:
    if hybrid.empty:
        return pd.DataFrame()
    frame = hybrid.copy()
    frame["date"] = pd.to_datetime(frame["time"], errors="coerce").dt.date
    grouped = frame.groupby("date")
    daily = pd.DataFrame({
        "temperature_2m_max": grouped["temperature_2m"].max(),
        "temperature_2m_min": grouped["temperature_2m"].min(),
        "precipitation_sum": grouped["precipitation"].sum(),
    }).reset_index()
    return daily


def _current_row(hybrid: pd.DataFrame, base_current: dict | None) -> dict:
    if base_current:
        return dict(base_current)
    if hybrid.empty:
        return {}
    now = pd.Timestamp.now(tz=None)
    stamps = pd.to_datetime(hybrid["time"], errors="coerce")
    try:
        index = int((stamps - now).abs().idxmin())
    except (ValueError, TypeError):
        index = 0
    row = hybrid.loc[index]
    return {
        "time": str(row.get("time")),
        "temperature_2m": _num(row.get("temperature_2m")),
        "dew_point_2m": _num(row.get("dew_point_2m")),
        "relative_humidity_2m": _num(row.get("relative_humidity_2m")),
        "surface_pressure": _num(row.get("surface_pressure")),
        "precipitation": _num(row.get("precipitation")),
        "wind_speed_10m": _num(row.get("wind_speed_10m")),
        "wind_direction_10m": _num(row.get("wind_direction_10m")),
    }


def train_location_model(
    latitude: float,
    longitude: float,
    days: int = 30,
    models_dir: Path | str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """Fetch training pairs, train, cache and score the local MOS model."""
    result = data_fetcher.fetch_training_pairs(latitude, longitude, days=days)
    if result.get("status") != "success":
        return {
            "status": "unavailable",
            "reason": result.get("reason", "Training pairs unavailable."),
        }

    pairs = result["frame"]
    bundle = calibrator.train_calibrator(pairs, latitude, longitude)
    if bundle is None:
        return {
            "status": "unavailable",
            "reason": f"Only {len(pairs)} usable pairs — need at least 48.",
        }

    path = calibrator.save_bundle(
        bundle, calibrator.model_path(latitude, longitude, models_dir)
    )
    try:
        storage.record_verification(
            latitude, longitude, bundle.get("metrics") or {}, db_path=db_path
        )
    except Exception:  # pragma: no cover
        pass

    return {
        "status": "success",
        "bundle": bundle,
        "metrics": bundle.get("metrics"),
        "path": str(path),
        "pairs": int(len(pairs)),
        "source": result.get("source"),
    }
