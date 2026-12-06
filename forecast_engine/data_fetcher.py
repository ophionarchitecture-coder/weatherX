"""Multi-model, climatology, observation and training-pair ingestion.

All network calls are defensive: every public ``fetch_*`` returns a dict
with ``status`` ``"success"`` or ``"unavailable"`` and never raises for
timeouts / HTTP errors / malformed payloads.  Parsing is split into pure
``parse_*`` helpers so it can be unit-tested without the network.

Sources (all keyless):

* **Open-Meteo forecast API** – multi-model ensemble
  (``ecmwf_ifs025``, ``gfs_seamless``, ``icon_seamless``).
* **Open-Meteo archive API** – 10–30 year daily reanalysis climatology.
* **Open-Meteo historical-forecast API** – archived model runs (training).
* **AviationWeather.gov** – nearest live METAR observation.
"""

from __future__ import annotations

import json
import math
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from weatherx.net import polite_get

OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_HIST_FORECAST = "https://historical-forecast-api.open-meteo.com/v1/forecast"
AVIATIONWEATHER_METAR = "https://aviationweather.gov/api/data/metar"

ENSEMBLE_MODELS: dict[str, str] = {
    "ecmwf_ifs025": "ECMWF IFS",
    "gfs_seamless": "NOAA GFS",
    "icon_seamless": "DWD ICON",
}

ENSEMBLE_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "surface_pressure",
    "wind_speed_10m",
    "wind_direction_10m",
]

CONVECTIVE_VARS = [
    "cape",
    "convective_inhibition",
    "lifted_index",
    "boundary_layer_height",
    "wet_bulb_temperature_2m",
    "temperature_850hPa",
    "temperature_500hPa",
    "wind_speed_850hPa",
    "wind_direction_850hPa",
    "wind_speed_500hPa",
    "geopotential_height_500hPa",
]

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"

# Raw-payload cache TTLs (seconds).  The UI caches parsed results for the
# Streamlit session; this second layer keeps cold starts and the local MOS
# training fast without re-hitting the public APIs.
CACHE_TTL = {
    "ensemble": 30 * 60,
    "convective": 30 * 60,
    "climatology": 3 * 24 * 3600,
    "metar": 5 * 60,
    "training": 24 * 3600,
}


def _cache_file(kind: str, latitude: float, longitude: float, tag: str = "") -> Path:
    key = f"{kind}_{float(latitude):.3f}_{float(longitude):.3f}{tag}"
    return DEFAULT_CACHE_DIR / f"{key}.json"


def _read_cache(path: Path, ttl: float) -> dict | None:
    try:
        if not path.exists():
            return None
        if time.time() - path.stat().st_mtime > ttl:
            return None
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError):
        return None


def _write_cache(path: Path, payload: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        temporary.replace(path)
    except (OSError, TypeError, ValueError):
        pass


def _cached_request(
    kind: str,
    latitude: float,
    longitude: float,
    url: str,
    params: dict,
    timeout: float,
    tag: str = "",
) -> dict | None:
    """Request with a raw-JSON disk cache (network failures never raise)."""
    path = _cache_file(kind, latitude, longitude, tag)
    cached = _read_cache(path, CACHE_TTL.get(kind, 600))
    if cached is not None:
        return cached
    payload = _request(url, params, timeout)
    if payload is not None:
        _write_cache(path, payload)
    return payload



# --------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres."""
    radius = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number


def _times(values: Any) -> pd.Series:
    return pd.to_datetime(pd.Series(values), errors="coerce")


def _request(url: str, params: dict, timeout: float, retries: int = 1) -> dict | None:
    """Serialized GET with a short 429 retry (the gate applies the cool-down)."""
    for attempt in range(retries + 1):
        try:
            response = polite_get(url, params=params, timeout=timeout)
        except requests.RequestException:
            return None
        if response.status_code == 204 or not response.content:
            return None
        if response.status_code == 429 and attempt < retries:
            continue
        try:
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError, TypeError):
            return None
        if not isinstance(payload, dict) or payload.get("error"):
            return None
        return payload
    return None


# --------------------------------------------------------------------
# Multi-model ensemble
# --------------------------------------------------------------------
def parse_ensemble_payload(payload: dict) -> dict:
    """Turn a multi-model Open-Meteo payload into aligned frames.

    Returns ``models`` (one frame per model), ``mean``/``std``/``low``/
    ``high`` frames indexed by time with one column per variable, and an
    ``agreement`` summary.  Pure function – no network.
    """
    hourly = (payload or {}).get("hourly") or {}
    time_values = hourly.get("time") or []
    if not time_values:
        return {"models": {}, "mean": pd.DataFrame(), "std": pd.DataFrame(),
                "low": pd.DataFrame(), "high": pd.DataFrame(),
                "agreement": {"models_used": [], "n_models": 0}}

    times = _times(time_values)
    models: dict[str, pd.DataFrame] = {}

    for key in ENSEMBLE_MODELS:
        columns: dict[str, pd.Series] = {}
        for var in ENSEMBLE_VARS:
            column = f"{var}_{key}"
            values = hourly.get(column)
            if values is None and len(ENSEMBLE_MODELS) == 1:
                values = hourly.get(var)
            if values is None or len(values) != len(times):
                continue
            columns[var] = pd.to_numeric(pd.Series(values), errors="coerce")
        if columns:
            frame = pd.DataFrame({"time": times, **columns}).dropna(subset=["time"])
            models[key] = frame.reset_index(drop=True)

    if not models:
        return {"models": {}, "mean": pd.DataFrame(), "std": pd.DataFrame(),
                "low": pd.DataFrame(), "high": pd.DataFrame(),
                "agreement": {"models_used": [], "n_models": 0}}

    long = []
    for key, frame in models.items():
        melted = frame.melt(id_vars="time", var_name="variable", value_name="value")
        melted["model"] = key
        long.append(melted)
    stacked = pd.concat(long, ignore_index=True)

    grouped = stacked.groupby(["time", "variable"])["value"]
    mean = grouped.mean().unstack()
    std = grouped.std(ddof=0).unstack()
    low = grouped.min().unstack()
    high = grouped.max().unstack()

    agreement = _agreement_summary(models, mean, std)
    return {
        "models": models,
        "mean": mean,
        "std": std,
        "low": low,
        "high": high,
        "agreement": agreement,
    }


def _agreement_summary(
    models: dict[str, pd.DataFrame], mean: pd.DataFrame, std: pd.DataFrame
) -> dict:
    temp_std = std.get("temperature_2m")
    precip_std = std.get("precipitation")
    temp_spread_mean = _num(temp_std.mean()) if temp_std is not None else None
    temp_spread_max = _num(temp_std.max()) if temp_std is not None else None
    precip_spread_mean = _num(precip_std.mean()) if precip_std is not None else None

    agreement_pct = None
    if temp_std is not None and not temp_std.dropna().empty:
        close = (temp_std.dropna() <= 1.5).mean()
        agreement_pct = round(float(close) * 100, 1)

    return {
        "models_used": [key for key in ENSEMBLE_MODELS if key in models],
        "labels": [ENSEMBLE_MODELS[k] for k in ENSEMBLE_MODELS if k in models],
        "n_models": len(models),
        "temperature_spread_mean_c": None if temp_spread_mean is None else round(temp_spread_mean, 2),
        "temperature_spread_max_c": None if temp_spread_max is None else round(temp_spread_max, 2),
        "precipitation_spread_mean_mm": None if precip_spread_mean is None else round(precip_spread_mean, 2),
        "agreement_pct": agreement_pct,
        "n_hours": int(len(mean)),
    }


def fetch_ensemble(
    latitude: float,
    longitude: float,
    forecast_days: int = 7,
    timeout: float = 25,
) -> dict:
    """Fetch ECMWF / GFS / ICON hourly forecasts for one point."""
    params = {
        "latitude": float(latitude),
        "longitude": float(longitude),
        "hourly": ",".join(ENSEMBLE_VARS),
        "models": ",".join(ENSEMBLE_MODELS),
        "forecast_days": int(max(1, min(16, forecast_days))),
        "timezone": "auto",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
        "temperature_unit": "celsius",
    }
    payload = _cached_request(
        "ensemble", latitude, longitude, OPEN_METEO_FORECAST, params, timeout,
        tag=f"_{int(max(1, min(16, forecast_days)))}d",
    )
    if payload is None:
        return {"status": "unavailable", "reason": "Multi-model ensemble request failed."}

    parsed = parse_ensemble_payload(payload)
    if not parsed["models"]:
        return {"status": "unavailable", "reason": "Multi-model payload contained no model data."}

    parsed.update(
        {
            "status": "success",
            "source": "Open-Meteo multi-model",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "timezone": payload.get("timezone"),
            "utc_offset_seconds": payload.get("utc_offset_seconds") or 0,
        }
    )
    return parsed


# --------------------------------------------------------------------
# Convective / pressure-level diagnostics
# --------------------------------------------------------------------
def fetch_convective(
    latitude: float,
    longitude: float,
    forecast_days: int = 2,
    timeout: float = 20,
) -> dict:
    """CAPE, CIN, lifted index, boundary layer and 850/500 hPa fields."""
    params = {
        "latitude": float(latitude),
        "longitude": float(longitude),
        "hourly": ",".join(CONVECTIVE_VARS),
        "forecast_days": int(max(1, min(7, forecast_days))),
        "timezone": "auto",
    }
    payload = _cached_request(
        "convective", latitude, longitude, OPEN_METEO_FORECAST, params, timeout,
        tag=f"_{int(max(1, min(7, forecast_days)))}d",
    )
    if payload is None:
        return {"status": "unavailable", "reason": "Convective diagnostics request failed."}

    hourly = payload.get("hourly") or {}
    times = _times(hourly.get("time") or [])
    if times.empty:
        return {"status": "unavailable", "reason": "No convective timestamps returned."}

    frame = pd.DataFrame({"time": times})
    for var in CONVECTIVE_VARS:
        values = hourly.get(var)
        if values is not None and len(values) == len(times):
            frame[var] = pd.to_numeric(pd.Series(values), errors="coerce")

    return {
        "status": "success",
        "frame": frame,
        "source": "Open-Meteo (model diagnostics)",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }


# --------------------------------------------------------------------
# Historical climatology (reanalysis archive)
# --------------------------------------------------------------------
def _season_mask(dates: pd.Series, target: date, half_window: int) -> pd.Series:
    """True for dates within ±``half_window`` calendar days of ``target``."""
    years = dates.dt.year
    anchors = pd.to_datetime(
        [f"{int(y):04d}-{target.month:02d}-{target.day:02d}" for y in years],
        errors="coerce",
    )
    diff = (dates - anchors).dt.days.abs()
    return diff <= half_window


def parse_climatology(payload: dict, target: date, half_window: int = 3) -> dict:
    """Parse an archive ``daily`` payload into normals + per-year history."""
    daily = (payload or {}).get("daily") or {}
    times = daily.get("time") or []
    if not times:
        return {"status": "unavailable", "reason": "No archive days returned."}

    frame = pd.DataFrame({"date": _times(times)})
    for column in ("temperature_2m_max", "temperature_2m_min", "precipitation_sum"):
        values = daily.get(column)
        if values is not None and len(values) == len(times):
            frame[column] = pd.to_numeric(pd.Series(values), errors="coerce")
    frame = frame.dropna(subset=["date"]).reset_index(drop=True)
    if frame.empty:
        return {"status": "unavailable", "reason": "Archive frame empty."}

    mask = _season_mask(frame["date"], target, half_window)
    season = frame[mask].copy()
    if season.empty:
        return {"status": "unavailable", "reason": "No archive days near this calendar date."}

    def _mean(column: str) -> float | None:
        if column not in season:
            return None
        value = season[column].mean()
        return None if pd.isna(value) else round(float(value), 2)

    def _quantile(column: str, q: float) -> float | None:
        if column not in season:
            return None
        value = season[column].quantile(q)
        return None if pd.isna(value) else round(float(value), 2)

    wet = season["precipitation_sum"].fillna(0) >= 1.0 if "precipitation_sum" in season else None

    normals = {
        "tmax_mean": _mean("temperature_2m_max"),
        "tmin_mean": _mean("temperature_2m_min"),
        "precip_mean": _mean("precipitation_sum"),
        "tmax_p90": _quantile("temperature_2m_max", 0.90),
        "tmax_p10": _quantile("temperature_2m_max", 0.10),
        "tmin_p90": _quantile("temperature_2m_min", 0.90),
        "tmin_p10": _quantile("temperature_2m_min", 0.10),
        "precip_p90": _quantile("precipitation_sum", 0.90),
        "wet_day_frequency_pct": (
            round(float(wet.mean()) * 100, 1) if wet is not None and not wet.empty else None
        ),
        "years": int(season["date"].dt.year.nunique()),
        "window_days": int(half_window * 2 + 1),
    }

    exact = season[
        (season["date"].dt.month == target.month) & (season["date"].dt.day == target.day)
    ].copy()
    if exact.empty:
        exact = season.sort_values("date").tail(1)

    history = []
    for _, row in exact.sort_values("date", ascending=False).iterrows():
        history.append(
            {
                "year": int(row["date"].year),
                "date": row["date"].date().isoformat(),
                "tmax": _num(row.get("temperature_2m_max")),
                "tmin": _num(row.get("temperature_2m_min")),
                "precip": _num(row.get("precipitation_sum")),
            }
        )

    return {
        "status": "success",
        "normals": normals,
        "history": history,
        "frame": season,
        "target_date": target.isoformat(),
    }


def fetch_climatology(
    latitude: float,
    longitude: float,
    years: int = 20,
    half_window: int = 3,
    timeout: float = 30,
) -> dict:
    """10–30 year daily reanalysis climatology around today's date."""
    today = date.today()
    start = date(max(1940, today.year - max(10, min(30, years))), 1, 1)
    end = today - timedelta(days=6)  # archive lags a few days
    if end <= start:
        return {"status": "unavailable", "reason": "Not enough archive history."}

    params = {
        "latitude": float(latitude),
        "longitude": float(longitude),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        # NOTE: multi-year archive responses are much faster when a fixed
        # timezone is requested (local-time conversion is done server-side).
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
        "timezone": "UTC",
    }
    payload = _cached_request(
        "climatology", latitude, longitude,
        OPEN_METEO_ARCHIVE, params, timeout, tag="",
    )
    if payload is None:
        return {"status": "unavailable", "reason": "Historical archive request failed."}

    parsed = parse_climatology(payload, today, half_window)
    if parsed.get("status") == "success":
        parsed["source"] = "Open-Meteo archive (reanalysis)"
        parsed["retrieved_at"] = datetime.now(timezone.utc).isoformat()
    return parsed


# --------------------------------------------------------------------
# Nearest live METAR
# --------------------------------------------------------------------
def parse_metar_rows(rows: list[dict], latitude: float, longitude: float) -> dict:
    """Pick the nearest station and normalise its observation."""
    if not rows:
        return {"status": "unavailable", "reason": "No METAR stations in range."}

    candidates = []
    for row in rows:
        lat, lon = _num(row.get("lat")), _num(row.get("lon"))
        if lat is None or lon is None:
            continue
        candidates.append((haversine_km(latitude, longitude, lat, lon), row))
    if not candidates:
        return {"status": "unavailable", "reason": "METAR rows had no coordinates."}

    distance, row = min(candidates, key=lambda item: item[0])

    observed_at = row.get("reportTime")
    observed_dt = None
    if observed_at:
        try:
            observed_dt = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00"))
        except ValueError:
            observed_dt = None
    if observed_dt is None and row.get("obsTime") is not None:
        try:
            observed_dt = datetime.fromtimestamp(float(row["obsTime"]), tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            observed_dt = None
    if observed_dt is None:
        observed_dt = datetime.now(timezone.utc)

    age_minutes = max(
        0.0,
        (datetime.now(timezone.utc) - observed_dt.astimezone(timezone.utc)).total_seconds() / 60.0,
    )

    wind_kt = _num(row.get("wspd"))
    return {
        "status": "success",
        "station": row.get("icaoId") or row.get("station_id"),
        "name": row.get("name"),
        "latitude": _num(row.get("lat")),
        "longitude": _num(row.get("lon")),
        "distance_km": round(distance, 1),
        "observed_at": observed_dt.isoformat(),
        "age_minutes": round(age_minutes, 0),
        "temperature_c": _num(row.get("temp")),
        "dew_point_c": _num(row.get("dewp")),
        "pressure_hpa": _num(row.get("altim")),
        "wind_speed_kmh": None if wind_kt is None else round(wind_kt * 1.852, 1),
        "wind_direction_deg": _num(row.get("wdir")),
        "raw": row.get("rawOb"),
        "source": "AviationWeather.gov METAR (live station)",
    }


def fetch_nearest_metar(
    latitude: float,
    longitude: float,
    timeout: float = 12,
    hours: int = 3,
) -> dict:
    """Nearest live METAR, expanding the search box until a station is found."""
    for radius in (1.5, 3.0, 6.0, 10.0):
        min_lat = max(-90.0, latitude - radius)
        max_lat = min(90.0, latitude + radius)
        min_lon = max(-180.0, longitude - radius)
        max_lon = min(180.0, longitude + radius)
        params = {
            "bbox": f"{min_lat:.3f},{min_lon:.3f},{max_lat:.3f},{max_lon:.3f}",
            "format": "json",
            "hours": int(hours),
        }
        try:
            response = polite_get(AVIATIONWEATHER_METAR, params=params, timeout=timeout)
        except requests.RequestException:
            return {"status": "unavailable", "reason": "METAR service unreachable."}
        if response.status_code == 204 or not response.content:
            continue
        if response.status_code != 200:
            continue
        try:
            rows = response.json()
        except ValueError:
            continue
        if isinstance(rows, list) and rows:
            return parse_metar_rows(rows, latitude, longitude)

    return {"status": "unavailable", "reason": "No live METAR station within 10°."}


# --------------------------------------------------------------------
# Training pairs: archived model forecast vs archive truth
# --------------------------------------------------------------------
def parse_training_frames(
    model_frame: pd.DataFrame, truth_frame: pd.DataFrame
) -> pd.DataFrame:
    """Merge archived model and archive truth frames on time."""
    if model_frame is None or truth_frame is None or model_frame.empty or truth_frame.empty:
        return pd.DataFrame()
    merged = model_frame.merge(truth_frame, on="time", how="inner", suffixes=("_model", "_obs"))
    merged = merged.dropna(subset=["temperature_2m_obs", "temperature_2m_model"])
    return merged.sort_values("time").reset_index(drop=True)


def _hourly_frame(payload: dict) -> pd.DataFrame:
    hourly = (payload or {}).get("hourly") or {}
    times = _times(hourly.get("time") or [])
    if times.empty:
        return pd.DataFrame()
    frame = pd.DataFrame({"time": times})
    for column, values in hourly.items():
        if column == "time" or not isinstance(values, list) or len(values) != len(times):
            continue
        frame[column] = pd.to_numeric(pd.Series(values), errors="coerce")
    return frame


def fetch_training_pairs(
    latitude: float,
    longitude: float,
    days: int = 30,
    cache_dir: Path | str | None = None,
    timeout: float = 75,
    max_cache_hours: float = 12.0,
) -> dict:
    """Archived model forecast vs archive truth, for MOS training.

    Uses the historical-forecast API (what the model predicted) and the
    archive API (reanalysis truth).  Results are cached on disk because
    the historical endpoints are slow on a cold cache.
    """
    days = int(max(7, min(120, days)))
    cache_root = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
    cache_root.mkdir(parents=True, exist_ok=True)
    cache_file = cache_root / f"pairs_{latitude:+.2f}_{longitude:+.2f}_{days}.csv"

    if cache_file.is_file():
        age_hours = (datetime.now().timestamp() - cache_file.stat().st_mtime) / 3600.0
        if age_hours <= max_cache_hours:
            try:
                cached = pd.read_csv(cache_file, parse_dates=["time"])
                if not cached.empty:
                    return {"status": "success", "frame": cached, "source": "disk cache"}
            except (OSError, ValueError):
                pass

    end = date.today() - timedelta(days=2)
    start = end - timedelta(days=days)
    common = {
        "latitude": float(latitude),
        "longitude": float(longitude),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "timezone": "auto",
    }
    hourly = "temperature_2m,relative_humidity_2m,dew_point_2m,surface_pressure,wind_speed_10m"

    model_payload = _request(
        OPEN_METEO_HIST_FORECAST, {**common, "hourly": hourly}, timeout
    )
    truth_payload = _request(
        OPEN_METEO_ARCHIVE, {**common, "hourly": hourly}, timeout
    )
    if model_payload is None or truth_payload is None:
        return {"status": "unavailable", "reason": "Training pair request failed or timed out."}

    model_frame = _hourly_frame(model_payload)
    truth_frame = _hourly_frame(truth_payload)
    pairs = parse_training_frames(model_frame, truth_frame)
    if pairs.empty:
        return {"status": "unavailable", "reason": "No overlapping model/truth pairs."}

    try:
        pairs.to_csv(cache_file, index=False)
    except OSError:
        pass

    return {
        "status": "success",
        "frame": pairs,
        "source": "historical-forecast + archive",
        "window_days": days,
    }
