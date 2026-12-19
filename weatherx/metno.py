"""MET Norway (met.no) Locationforecast 2.0 — independent keyless fallback.

Open-Meteo occasionally answers datacenter IP ranges with HTTP 429 (shared
cloud egress addresses).  Retrying the same host cannot recover from that, so
this module provides a second, genuinely independent public model source.

API: https://api.met.no/weatherapi/locationforecast/2.0/complete
* no API key, but a descriptive ``User-Agent`` is required by MET Norway's
  terms of service (override with ``METNO_USER_AGENT``),
* responses are cached briefly so Streamlit reruns do not re-request,
* the payload is converted into the same shape as
  :func:`weatherx.provider.fetch_weather` so the rest of the app is unchanged.

Only fields MET Norway actually publishes are populated.  Everything else is
left as ``None``/NaN and rendered as unknown — no substitute values are
invented.
"""

from __future__ import annotations

import copy
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from .meteorology import safe_float
from .net import polite_get

METNO_URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
REQUEST_TIMEOUT_SECONDS = 25
SOURCE_NAME = "MET Norway (fallback)"

USER_AGENT = os.environ.get("METNO_USER_AGENT") or (
    "OPHION-METEO/2.0 (weather dashboard; "
    "https://github.com/ophionarchitecture-coder/weatherX)"
)

CACHE_TTL_SECONDS = 900
FAILURE_TTL_SECONDS = 120

_CACHE: dict[tuple[float, float, int], dict[str, Any]] = {}
_CACHE_LOCK = threading.Lock()
_BUILD_LOCK = threading.Lock()

# MET Norway symbol_code -> WMO 4677 weather code used by the rest of the app.
_SYMBOL_TO_WMO: dict[str, int] = {
    "clearsky": 0,
    "fair": 1,
    "partlycloudy": 2,
    "cloudy": 3,
    "fog": 45,
    "lightrain": 61,
    "rain": 63,
    "heavyrain": 65,
    "lightrainshowers": 80,
    "rainshowers": 81,
    "heavyrainshowers": 82,
    "lightsleet": 68,
    "sleet": 69,
    "heavysleet": 69,
    "lightsnow": 71,
    "snow": 73,
    "heavysnow": 75,
    "lightsnowshowers": 85,
    "snowshowers": 86,
    "heavysnowshowers": 86,
}
_THUNDER_WMO = 95

# Hourly fields the rest of the app understands (Open-Meteo naming).
_HOURLY_COLUMNS = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "apparent_temperature",
    "precipitation",
    "precipitation_probability",
    "rain",
    "showers",
    "snowfall",
    "weather_code",
    "cloud_cover",
    "pressure_msl",
    "surface_pressure",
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
    "soil_moisture_7_to_28cm",
    "soil_temperature_6cm",
    "is_day",
]


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "reason": reason,
        "source": SOURCE_NAME,
        "station": None,
    }


def _base_symbol(symbol: str | None) -> str | None:
    """Strip the ``_day`` / ``_night`` / ``_polartwilight`` suffix."""
    if not symbol:
        return None
    for suffix in ("_polartwilight", "_day", "_night"):
        if symbol.endswith(suffix):
            return symbol[: -len(suffix)]
    return symbol


def wmo_from_symbol(symbol: str | None) -> int | None:
    """Translate a MET Norway symbol code to a WMO code (best effort)."""
    base = _base_symbol(symbol)
    if not base:
        return None
    if "thunder" in base:
        return _THUNDER_WMO
    return _SYMBOL_TO_WMO.get(base)


def day_flag_from_symbol(symbol: str | None) -> int | None:
    if not symbol:
        return None
    if symbol.endswith("_day") or symbol.endswith("_polartwilight"):
        return 1
    if symbol.endswith("_night"):
        return 0
    return None


def _surface_pressure_hpa(pressure_msl_hpa: float | None, elevation_m: float | None) -> float | None:
    """Barometric reduction from mean-sea-level pressure to station level."""
    if pressure_msl_hpa is None or elevation_m is None:
        return None
    try:
        return float(pressure_msl_hpa) * (1.0 - 2.25577e-5 * float(elevation_m)) ** 5.25588
    except (TypeError, ValueError, OverflowError):
        return None


def _timeseries_rows(payload: dict) -> pd.DataFrame:
    """Flatten ``properties.timeseries`` into one row per published step."""
    series = ((payload.get("properties") or {}).get("timeseries")) or []
    rows: list[dict[str, Any]] = []
    for item in series:
        if not isinstance(item, dict):
            continue
        stamp = pd.to_datetime(item.get("time"), utc=True, errors="coerce")
        if pd.isna(stamp):
            continue
        data = item.get("data") or {}
        instant = (data.get("instant") or {}).get("details") or {}
        next_1 = data.get("next_1_hours") or {}
        next_6 = data.get("next_6_hours") or {}
        next_12 = data.get("next_12_hours") or {}
        period = next_1 or next_6 or next_12
        period_details = period.get("details") or {}
        symbol = (period.get("summary") or {}).get("symbol_code")

        def _num(value: Any) -> float | None:
            return safe_float(value)

        rows.append(
            {
                "time": stamp.tz_convert(None),
                "temperature": _num(instant.get("air_temperature")),
                "apparent": _num(instant.get("apparent_air_temperature")),
                "humidity": _num(instant.get("relative_humidity")),
                "dew_point": _num(instant.get("dew_point_temperature")),
                "pressure_msl": _num(instant.get("air_pressure_at_sea_level")),
                "cloud": _num(instant.get("cloud_area_fraction")),
                "wind_ms": _num(instant.get("wind_speed")),
                "wind_dir": _num(instant.get("wind_from_direction")),
                "uv": _num(instant.get("ultraviolet_index_clear_sky")),
                "precip_amount": _num(period_details.get("precipitation_amount")),
                "symbol": symbol,
                "weather_code": wmo_from_symbol(symbol),
                "is_day": day_flag_from_symbol(symbol),
            }
        )
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values("time").reset_index(drop=True)


def _hourly_frame(rows: pd.DataFrame, forecast_days: int) -> pd.DataFrame:
    """Resample the published steps onto a continuous hourly UTC grid."""
    start = rows["time"].iloc[0].floor("h")
    end = start + pd.Timedelta(days=max(1, int(forecast_days)))
    index = pd.date_range(start, end, freq="h", inclusive="left")
    source = rows.set_index("time")

    frame = pd.DataFrame(index=index)

    def _interpolate(column: str) -> pd.Series:
        values = source[column]
        if values.dropna().empty:
            return pd.Series(float("nan"), index=index)
        combined = values.reindex(values.index.union(index))
        combined = combined.interpolate(method="time", limit_direction="both")
        return combined.reindex(index)

    frame["temperature_2m"] = _interpolate("temperature")
    frame["apparent_temperature"] = _interpolate("apparent")
    frame["relative_humidity_2m"] = _interpolate("humidity").clip(lower=0, upper=100)
    frame["dew_point_2m"] = _interpolate("dew_point")
    frame["pressure_msl"] = _interpolate("pressure_msl")
    frame["cloud_cover"] = _interpolate("cloud").clip(lower=0, upper=100)
    frame["wind_speed_10m"] = _interpolate("wind_ms") * 3.6  # m/s -> km/h
    frame["uv_index"] = _interpolate("uv")

    # Direction is circular: forward-fill instead of interpolating across 0/360.
    frame["wind_direction_10m"] = source["wind_dir"].reindex(index, method="ffill")

    # Categorical steps: carry the code forward to the next published step.
    frame["weather_code"] = source["weather_code"].reindex(index, method="ffill")
    frame["is_day"] = source["is_day"].reindex(index, method="ffill")

    # Precipitation is a period total: spread it evenly over the hours it covers.
    precipitation = pd.Series(0.0, index=index)
    amounts = source["precip_amount"].fillna(0.0)
    stamps = list(source.index)
    for position, stamp in enumerate(stamps):
        next_stamp = stamps[position + 1] if position + 1 < len(stamps) else stamp + pd.Timedelta(hours=1)
        hours = pd.date_range(stamp, next_stamp, freq="h", inclusive="left")
        if len(hours) == 0:
            continue
        share = float(amounts.loc[stamp]) / len(hours)
        precipitation.loc[precipitation.index.isin(hours)] += share
    frame["precipitation"] = precipitation.clip(lower=0)

    # Fields MET Norway does not publish stay unknown rather than invented.
    for column in _HOURLY_COLUMNS:
        if column not in frame.columns:
            frame[column] = float("nan")
    frame["rain"] = frame["precipitation"]
    frame.index.name = "time"
    frame = frame.reset_index()
    return frame[["time", *_HOURLY_COLUMNS]]


def _daily_payload(hourly: pd.DataFrame) -> dict[str, list[Any]]:
    """Daily aggregates in the same field names Open-Meteo returns."""
    frame = hourly.copy()
    frame["date"] = pd.to_datetime(frame["time"], errors="coerce").dt.date
    frame = frame.dropna(subset=["date"])

    dates: list[str] = []
    t_max: list[Any] = []
    t_min: list[Any] = []
    rain_sum: list[Any] = []
    wind_max: list[Any] = []
    code: list[Any] = []

    for day, group in frame.groupby("date", sort=True):
        dates.append(day.isoformat())
        t_max.append(_stat(group.get("temperature_2m"), "max"))
        t_min.append(_stat(group.get("temperature_2m"), "min"))
        rain_sum.append(_stat(group.get("precipitation"), "sum"))
        wind_max.append(_stat(group.get("wind_speed_10m"), "max"))
        codes = group.get("weather_code").dropna()
        code.append(int(codes.mode().iloc[0]) if not codes.empty else None)

    return {
        "time": dates,
        "temperature_2m_max": t_max,
        "temperature_2m_min": t_min,
        "precipitation_sum": rain_sum,
        "precipitation_probability_max": [None] * len(dates),
        "wind_speed_10m_max": wind_max,
        "weather_code": code,
        "sunrise": [None] * len(dates),
        "sunset": [None] * len(dates),
        "et0_fao_evapotranspiration": [None] * len(dates),
        "shortwave_radiation_sum": [None] * len(dates),
    }


def _stat(series: pd.Series | None, how: str) -> float | None:
    if series is None:
        return None
    values = pd.to_numeric(series, errors="coerce").dropna()
    if values.empty:
        return None
    if how == "max":
        return float(values.max())
    if how == "min":
        return float(values.min())
    return float(values.sum())


def _daily_frame(daily: dict[str, Any]) -> pd.DataFrame:
    """Mirror :func:`weatherx.provider.daily_to_frame` without importing it."""
    times = daily.get("time") or []
    if not times:
        return pd.DataFrame()
    data: dict[str, Any] = {"date": list(times)}
    for key, value in daily.items():
        if key == "time":
            continue
        data[key] = list(value) if isinstance(value, list) else value
    frame = pd.DataFrame(data)
    for column in (
        "temperature_2m_max",
        "temperature_2m_min",
        "precipitation_sum",
        "precipitation_probability_max",
        "wind_speed_10m_max",
        "et0_fao_evapotranspiration",
        "shortwave_radiation_sum",
    ):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame


def parse_locationforecast(payload: dict, forecast_days: int = 7) -> dict[str, Any] | None:
    """Convert a MET Norway response into the app's weather payload contract."""
    rows = _timeseries_rows(payload)
    if rows.empty:
        return None

    hourly = _hourly_frame(rows, forecast_days)
    if hourly.empty:
        return None

    geometry = (payload.get("geometry") or {}).get("coordinates") or []
    longitude = safe_float(geometry[0]) if len(geometry) >= 2 else None
    latitude = safe_float(geometry[1]) if len(geometry) >= 2 else None
    elevation = safe_float(geometry[2]) if len(geometry) >= 3 else None

    daily = _daily_payload(hourly)
    daily_frame = _daily_frame(daily)

    first = hourly.iloc[0]
    pressure_msl = safe_float(first.get("pressure_msl"))
    surface_pressure = _surface_pressure_hpa(pressure_msl, elevation)

    def _value(column: str) -> Any:
        value = safe_float(first.get(column))
        return value if value == value else None

    code = _value("weather_code")
    current = {
        "time": pd.Timestamp(first["time"]).isoformat(),
        "temperature_2m": _value("temperature_2m"),
        "relative_humidity_2m": _value("relative_humidity_2m"),
        "dew_point_2m": _value("dew_point_2m"),
        "apparent_temperature": _value("apparent_temperature"),
        "is_day": _value("is_day"),
        "precipitation": _value("precipitation"),
        "rain": _value("precipitation"),
        "showers": None,
        "snowfall": None,
        "weather_code": int(code) if code is not None else None,
        "cloud_cover": _value("cloud_cover"),
        "surface_pressure": surface_pressure,
        "pressure_msl": pressure_msl,
        "wind_speed_10m": _value("wind_speed_10m"),
        "wind_direction_10m": _value("wind_direction_10m"),
        "wind_gusts_10m": None,
        "visibility": None,
        "uv_index": _value("uv_index"),
        "shortwave_radiation": None,
        "et0_fao_evapotranspiration": None,
        "vapour_pressure_deficit": None,
        "soil_moisture_0_to_7cm": None,
        "soil_temperature_0cm": None,
    }

    units = {
        "temperature_2m": "°C",
        "relative_humidity_2m": "%",
        "dew_point_2m": "°C",
        "apparent_temperature": "°C",
        "precipitation": "mm",
        "cloud_cover": "%",
        "pressure_msl": "hPa",
        "surface_pressure": "hPa",
        "wind_speed_10m": "km/h",
        "wind_direction_10m": "°",
        "uv_index": "",
    }

    return {
        "status": "success",
        "source": SOURCE_NAME,
        "data_type": "model_estimate",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "requested_latitude": latitude,
        "requested_longitude": longitude,
        "latitude": latitude,
        "longitude": longitude,
        "elevation_m": elevation,
        "timezone": "UTC",
        "timezone_abbreviation": "UTC",
        "utc_offset_seconds": 0,
        "generationtime_ms": None,
        "current": current,
        "current_units": units,
        "hourly": hourly,
        "hourly_units": units,
        "daily": daily,
        "daily_frame": daily_frame,
        "daily_units": {"temperature_2m_max": "°C", "precipitation_sum": "mm"},
        "units": units,
        "provider_note": (
            "MET Norway Locationforecast; MET Norway publishes fewer variables "
            "than Open-Meteo, so unavailable fields are shown as unknown."
        ),
    }


def _cached(key: tuple[float, float, int], now: float) -> dict[str, Any] | None:
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
    if not entry:
        return None
    if now - entry["timestamp"] >= entry["ttl"]:
        return None
    result = copy.deepcopy(entry["result"])
    result["cache"] = {"hit": True, "age_seconds": round(now - entry["timestamp"], 1)}
    return result


def fetch_metno(
    latitude: float,
    longitude: float,
    forecast_days: int = 7,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Fetch MET Norway's forecast, converted to the app's payload contract.

    Never raises: returns ``{"status": "unavailable", "reason": ...}`` on any
    network, HTTP or parsing problem.  Successful lookups are cached for 15
    minutes, failures for two minutes.
    """
    try:
        lat = float(latitude)
        lon = float(longitude)
        days = int(max(1, min(10, forecast_days)))
    except (TypeError, ValueError):
        return _unavailable("invalid coordinates")

    key = (round(lat, 2), round(lon, 2), days)
    if not force:
        cached = _cached(key, time.time())
        if cached is not None:
            return cached

    with _BUILD_LOCK:
        if not force:
            cached = _cached(key, time.time())
            if cached is not None:
                return cached

        started = time.time()
        try:
            response = polite_get(
                METNO_URL,
                params={"lat": f"{lat:.4f}", "lon": f"{lon:.4f}"},
                timeout=REQUEST_TIMEOUT_SECONDS,
                headers={"User-Agent": USER_AGENT},
            )
            if response.status_code == 429:
                result = _unavailable(
                    "MET Norway asked us to slow down (HTTP 429); try again shortly."
                )
            elif response.status_code != 200:
                result = _unavailable(f"MET Norway HTTP {response.status_code}.")
            else:
                payload = response.json()
                parsed = parse_locationforecast(payload, days)
                result = parsed if parsed is not None else _unavailable(
                    "MET Norway returned no usable forecast steps."
                )
        except Exception as error:  # never let the fallback crash the page
            result = _unavailable(f"MET Norway unavailable: {type(error).__name__}.")

        ttl = CACHE_TTL_SECONDS if result.get("status") == "success" else FAILURE_TTL_SECONDS
        result["cache"] = {
            "hit": False,
            "age_seconds": 0.0,
            "ttl_seconds": ttl,
            "elapsed_seconds": round(time.time() - started, 2),
        }
        with _CACHE_LOCK:
            _CACHE[key] = {
                "timestamp": time.time(),
                "ttl": ttl,
                "result": copy.deepcopy(result),
            }
    return result


def reset_cache() -> None:
    """Clear the in-process cache (tests / manual troubleshooting)."""
    with _CACHE_LOCK:
        _CACHE.clear()
