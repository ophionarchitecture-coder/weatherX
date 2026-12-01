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
    """
    validate_coordinates(latitude, longitude)

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": CURRENT_REQUESTED,
        "hourly": HOURLY_REQUESTED,
        "daily": DAILY_REQUESTED,
        "forecast_days": int(forecast_days),
        "timezone": "auto",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
        "temperature_unit": "celsius",
    }

    try:
        # Retry with exponential backoff when the provider rate-limits us (HTTP 429).
        response = None
        for attempt in range(3):
            response = requests.get(OPEN_METEO_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
            if response.status_code != 429 or attempt == 2:
                break
            time.sleep(5 * (2 ** attempt))
        response.raise_for_status()
        payload = response.json()

        if payload.get("error"):
            return {"status": "unavailable", "reason": payload.get("reason", "Weather provider returned an error.")}

        current = payload.get("current")
        if not isinstance(current, dict):
            return {"status": "unavailable", "reason": "No current conditions were returned."}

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

    except requests.Timeout:
        return {"status": "unavailable", "reason": "Weather request timed out. Try again."}
    except requests.HTTPError as error:
        return {"status": "unavailable", "reason": f"Weather provider HTTP error: {error}"}
    except requests.RequestException as error:
        return {"status": "unavailable", "reason": f"Network connection error: {error}"}
    except (ValueError, KeyError, TypeError) as error:
        return {"status": "unavailable", "reason": f"Weather data could not be processed: {error}"}
