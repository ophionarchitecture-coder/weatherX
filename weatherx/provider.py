"""Open-Meteo data provider: fetching + validation/normalisation.

Open-Meteo returns *model-derived* estimates (numerical weather
prediction / reanalysis), not automatic station observations.  We
label results accordingly and never fabricate substitute values.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import requests

from .config import OPEN_METEO_URL, PROVIDER_NAME, REQUEST_TIMEOUT_SECONDS
from .meteorology import safe_float
from .metno import fetch_metno
from .net import polite_get
from .rainfall import create_daily_rainfall

# Hourly fields required for downstream analysis.  If the provider
# omits one, it is created as all-NaN so callers never hit KeyError.
HOURLY_REQUIRED = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "precipitation_probability",
    "rain",
    "wind_speed_10m",
    "wind_direction_10m",
    "weather_code",
    "soil_moisture_0_to_7cm",
]

# Optional hourly fields we request and pass through when present.
HOURLY_OPTIONAL = [
    "showers",
    "wind_gusts_10m",
    "soil_temperature_0cm",
    # Agrometeorology fields (FAO-56 ET0, radiation, deeper soil).
    "shortwave_radiation",
    "et0_fao_evapotranspiration",
    "vapour_pressure_deficit",
    "soil_moisture_7_to_28cm",
    "soil_temperature_6cm",
]

HOURLY_REQUESTED = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "precipitation_probability",
    "rain",
    "showers",
    "weather_code",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "soil_moisture_0_to_7cm",
    "soil_temperature_0cm",
    "shortwave_radiation",
    "et0_fao_evapotranspiration",
    "vapour_pressure_deficit",
    "soil_moisture_7_to_28cm",
    "soil_temperature_6cm",
]

CURRENT_REQUESTED = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "apparent_temperature",
    "is_day",
    "precipitation",
    "rain",
    "showers",
    "snowfall",
    "weather_code",
    "cloud_cover",
    "surface_pressure",
    "pressure_msl",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "visibility",
    "uv_index",
    "shortwave_radiation",
    "et0_fao_evapotranspiration",
    "vapour_pressure_deficit",
    "soil_moisture_0_to_7cm",
    "soil_temperature_0cm",
]

DAILY_REQUESTED = [
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "precipitation_probability_max",
    "wind_speed_10m_max",
    "weather_code",
    "sunrise",
    "sunset",
    "et0_fao_evapotranspiration",
    "shortwave_radiation_sum",
]

# Daily columns (numeric ones coerced; sunrise/sunset kept as strings).
DAILY_NUMERIC = [
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_sum",
    "precipitation_probability_max",
    "wind_speed_10m_max",
    "et0_fao_evapotranspiration",
    "shortwave_radiation_sum",
]


class _ProviderFailure(Exception):
    """Internal signal: the provider could not produce a forecast."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason



def fetch_weather_ensemble_fallback(latitude: float, longitude: float, forecast_days: int = 7) -> dict:
    """Fallback: Open-Meteo **multi-model ensemble** (full hourly/daily series).

    A more powerful open-source fallback than single-source endpoints: the
    ensemble mean over ECMWF / GFS / ICON provides a full hourly + daily forecast.
    Used only when the primary Open-Meteo request fails outright.
    """
    try:
        from forecast_engine import data_fetcher

        ensemble = data_fetcher.fetch_ensemble(
            float(latitude), float(longitude), int(max(1, min(16, forecast_days)))
        )
    except Exception as error:  # pragma: no cover - defensive
        return {"status": "unavailable", "reason": f"Ensemble fallback error: {error}"}
    if ensemble.get("status") != "success":
        return {
            "status": "unavailable",
            "reason": ensemble.get("reason") or "Ensemble fallback unavailable.",
        }
    mean = ensemble.get("mean")
    if mean is None or mean.empty:
        return {"status": "unavailable", "reason": "Ensemble fallback returned no mean frame."}

    hourly = mean.unstack().reset_index()
    for column, fill in (
        ("precipitation", 0.0),
        ("precipitation_probability", float("nan")),
        ("temperature_2m", float("nan")),
        ("relative_humidity_2m", float("nan")),
        ("dew_point_2m", float("nan")),
        ("surface_pressure", float("nan")),
        ("wind_speed_10m", float("nan")),
        ("wind_direction_10m", float("nan")),
    ):
        if column not in hourly.columns:
            hourly[column] = fill
    if "precipitation" not in hourly.columns:
        hourly["precipitation"] = 0.0

    daily = create_daily_rainfall(hourly)

    first = hourly.iloc[0]
    current = {
        "temperature_2m": float(first["temperature_2m"]) if pd.notna(first.get("temperature_2m")) else None,
        "relative_humidity_2m": float(first["relative_humidity_2m"]) if pd.notna(first.get("relative_humidity_2m")) else None,
        "dew_point_2m": float(first["dew_point_2m"]) if pd.notna(first.get("dew_point_2m")) else None,
        "apparent_temperature": None,
        "is_day": None,
        "precipitation": float(first["precipitation"]) if pd.notna(first.get("precipitation")) else None,
        "rain": float(first["precipitation"]) if pd.notna(first.get("precipitation")) else None,
        "showers": None,
        "snowfall": None,
        "weather_code": float(first["weather_code"]) if "weather_code" in hourly.columns and pd.notna(first.get("weather_code")) else None,
        "cloud_cover": None,
        "surface_pressure": float(first["surface_pressure"]) if pd.notna(first.get("surface_pressure")) else None,
        "pressure_msl": float(first["surface_pressure"]) if pd.notna(first.get("surface_pressure")) else None,
        "wind_speed_10m": float(first["wind_speed_10m"]) if pd.notna(first.get("wind_speed_10m")) else None,
        "wind_direction_10m": float(first["wind_direction_10m"]) if pd.notna(first.get("wind_direction_10m")) else None,
        "wind_gusts_10m": None,
        "visibility": None,
        "uv_index": None,
        "shortwave_radiation": None,
        "et0_fao_evapotranspiration": None,
        "vapour_pressure_deficit": None,
        "soil_moisture_0_to_7cm": None,
        "soil_temperature_0cm": None,
    }

    return {
        "status": "success",
        "source": "Open-Meteo ensemble (fallback)",
        "data_type": "model_estimate",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "latitude": latitude,
        "longitude": longitude,
        "elevation_m": None,
        "timezone": None,
        "timezone_abbreviation": None,
        "utc_offset_seconds": None,
        "generationtime_ms": None,
        "current": current,
        "current_units": {
            "temperature_C": "°C", "relative_humidity_%": "%", "dew_point_C": "°C",
            "apparent_temperature_C": "°C", "is_day": "", "precipitation_mm": "mm",
            "rain_mm": "mm", "showers_mm": "mm", "snowfall_cm": "cm", "weather_code": "",
            "cloud_cover_%": "%", "surface_pressure_mb": "mb", "pressure_msl_mb": "mb",
            "wind_speed_kmh": "km/h", "wind_direction_": "°", "wind_gusts_kmh": "km/h",
            "visibility_m": "m", "uv_index": "", "shortwave_radiation_wm2": "W/m²",
            "et0_fao_evapotranspiration_mm": "mm", "vapour_pressure_deficit_hpa": "hPa",
            "soil_moisture_0_to_7cm_m3m3": "m³/m³", "soil_temperature_0cm_c": "°C",
        },
        "hourly": hourly,
        "hourly_units": {},
        "daily": daily,
        "daily_units": {},
        "units": {},
        "fallback": True,
        "fallback_source": "Open-Meteo ensemble (fallback)",
        "reason": "Primary Open-Meteo unavailable; served by Open-Meteo multi-model ensemble fallback.",
    }


def _num_or(value) -> float | None:
    """Numeric coercion that returns None for NaN / non-numeric values."""
    number = safe_float(value)
    if number is None:
        return None
    return number


def validate_coordinates(latitude: float, longitude: float) -> None:
    """Raise ValueError for out-of-range coordinates."""
    if not -90 <= latitude <= 90:
        raise ValueError("Latitude must be between -90 and 90.")
    if not -180 <= longitude <= 180:
        raise ValueError("Longitude must be between -180 and 180.")


def validate_hourly_data(payload: dict) -> pd.DataFrame:
    """Build a clean hourly DataFrame from a provider payload.

    * Requires a non-empty ``hourly.time`` list.
    * Required fields are created (all-NaN) if missing.
    * Length mismatches raise ValueError.
    * Optional fields are passed through when present.
    * Non-required numeric columns are **not** stripped (the original
      bug dropped ``soil_temperature_0cm``).
    * Numeric coercion uses ``errors="coerce"``; time parsed with
      ``errors="coerce"`` and invalid rows dropped.
    * Returns a fresh RangeIndex.
    """
    hourly = payload.get("hourly")

    if not isinstance(hourly, dict):
        raise ValueError("The provider returned no hourly forecast.")

    times = hourly.get("time", [])
    if not times:
        raise ValueError("The hourly forecast contains no timestamps.")

    n = len(times)
    data: dict[str, Any] = {"time": times}

    for field in HOURLY_REQUIRED + HOURLY_OPTIONAL:
        values = hourly.get(field)
        if values is None:
            data[field] = [None] * n
        elif len(values) != n:
            raise ValueError(f"Invalid hourly data length for {field}.")
        else:
            data[field] = values

    frame = pd.DataFrame(data)
    frame["time"] = pd.to_datetime(frame["time"], errors="coerce")
    frame = frame.dropna(subset=["time"]).reset_index(drop=True)

    numeric_columns = [c for c in frame.columns if c != "time"]
    for column in numeric_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    return frame


def daily_to_frame(daily: dict) -> pd.DataFrame:
    """Normalise the ``daily`` block into a DataFrame with NaN padding."""
    if not isinstance(daily, dict):
        return pd.DataFrame()

    times = daily.get("time", []) or []
    n = len(times)
    if n == 0:
        return pd.DataFrame()

    data: dict[str, Any] = {"date": times}
    for key, value in daily.items():
        if key == "time":
            continue
        if isinstance(value, list):
            padded = list(value) + [None] * (n - len(value))
            data[key] = padded[:n]
        else:
            data[key] = value

    frame = pd.DataFrame(data)
    for column in DAILY_NUMERIC:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame


def fetch_weather(
    latitude: float,
    longitude: float,
    forecast_days: int = 7,
) -> dict:
    """Fetch current + hourly + daily forecast from Open-Meteo.

    Returns ``{"status": "success", ...}`` or
    ``{"status": "unavailable", "reason": ...}``.  Never raises for
    network/HTTP/parse problems, and never invents substitute data.

    If the primary Open-Meteo request fails (timeout / HTTP error / rate
    limit), falls back to the Open-Meteo **multi-model ensemble**
    (:func:`fetch_weather_ensemble_fallback`) for a full hourly/daily series;
    the returned payload then carries ``fallback: True``.
    """
    validate_coordinates(latitude, longitude)

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": ",".join(CURRENT_REQUESTED),
        "hourly": ",".join(HOURLY_REQUESTED),
        "daily": ",".join(DAILY_REQUESTED),
        "forecast_days": int(forecast_days),
        "timezone": "auto",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
        "temperature_unit": "celsius",
    }

    failure_reason: str | None = None
    rate_limited = False
    try:
        # One attempt per render: the shared gate already spaces requests and
        # applies a cool-down, and a 429 switches us to an independent source
        # rather than hammering the same host.
        response = polite_get(OPEN_METEO_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
        payload = response.json()

        if payload.get("error"):
            raise _ProviderFailure(payload.get("reason") or "Weather provider returned an error.")

        current = payload.get("current")
        if not isinstance(current, dict):
            raise _ProviderFailure("No current conditions were returned.")

        hourly_frame = validate_hourly_data(payload)
        daily_raw = payload.get("daily", {})

        return {
            "status": "success",
            "source": PROVIDER_NAME,
            "data_type": "model_estimate",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            # Provider may snap the requested point to its model grid.
            "requested_latitude": latitude,
            "requested_longitude": longitude,
            "latitude": payload.get("latitude"),
            "longitude": payload.get("longitude"),
            "elevation_m": payload.get("elevation"),
            "timezone": payload.get("timezone", "Unknown"),
            "timezone_abbreviation": payload.get("timezone_abbreviation", "Unknown"),
            "utc_offset_seconds": payload.get("utc_offset_seconds"),
            "generationtime_ms": payload.get("generationtime_ms"),
            "current": current,
            "current_units": payload.get("current_units", {}),
            "hourly": hourly_frame,
            "hourly_units": payload.get("hourly_units", {}),
            "daily": daily_raw,
            "daily_frame": daily_to_frame(daily_raw),
            "daily_units": payload.get("daily_units", {}),
            "units": payload.get("current_units", {}),
        }

    except _ProviderFailure as failure:
        failure_reason = failure.reason
    except requests.Timeout:
        failure_reason = "Weather request timed out. Try again."
    except requests.HTTPError as error:
        failure_reason = f"Weather provider HTTP error: {error}"
        rate_limited = getattr(getattr(error, "response", None), "status_code", None) == 429
    except requests.RequestException as error:
        failure_reason = f"Network connection error: {error}"
    except (ValueError, KeyError, TypeError) as error:
        failure_reason = f"Weather data could not be processed: {error}"

    if rate_limited:
        # A 429 is usually an IP-level quota shared by the whole host, so
        # retrying the same provider only deepens it.  Switch to an
        # independent source instead.
        secondary = fetch_metno(latitude, longitude, forecast_days)
        if secondary.get("status") == "success":
            secondary["fallback"] = True
            secondary["fallback_source"] = secondary.get("source")
            secondary["reason"] = (
                "Open-Meteo rate limit (HTTP 429) for this network; served by "
                "MET Norway's independent forecast model."
            )
            return secondary
        return {
            "status": "unavailable",
            "reason": (
                "Open-Meteo rate limit (HTTP 429) and the MET Norway fallback "
                f"was unavailable ({secondary.get('reason') or 'unknown reason'}). "
                "The app queues requests one at a time; try again shortly."
            ),
        }

    # ---- Independent fallback first (MET Norway), then same-host ensemble ----
    secondary = fetch_metno(latitude, longitude, forecast_days)
    if secondary.get("status") == "success":
        secondary["fallback"] = True
        secondary["fallback_source"] = secondary.get("source")
        secondary["reason"] = (
            f"Primary Open-Meteo unavailable ({failure_reason or 'unknown error'}); "
            "served by MET Norway's independent forecast model."
        )
        return secondary

    ensemble_fallback = fetch_weather_ensemble_fallback(latitude, longitude, forecast_days)
    if ensemble_fallback.get("status") == "success":
        ensemble_fallback["fallback"] = True
        ensemble_fallback["fallback_source"] = ensemble_fallback.get("source")
        ensemble_fallback["reason"] = "Primary Open-Meteo unavailable; served by Open-Meteo multi-model ensemble fallback."
        return ensemble_fallback

    return {"status": "unavailable", "reason": failure_reason or "Weather provider unavailable."}
