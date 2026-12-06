"""Live airport observations (METAR / TAF) for the nearest reporting station.

Uses the optional :mod:`avwx` package to

1. resolve the closest station that actually publishes weather reports, and
2. fetch + decode the current METAR (and optionally the TAF).

Everything is defensive: any network, parsing, or package failure is turned into
a structured ``status="unavailable"`` result with a human-readable ``reason``.
Results are cached in-process for :data:`CACHE_TTL_SECONDS` so reruns and page
refreshes do not hammer the upstream service.

No network access happens at import time.  Coordinates are validated before use.

Normalised units in the returned observation:

* temperature / dew point      [deg C]
* relative humidity            [%]
* wind speed / gust            [km/h]
* direction                    [deg]
* visibility                   [km]
* pressure (altimeter)         [hPa]
* cloud bases                  [ft AGL]
"""

from __future__ import annotations

import copy
import datetime as _dt
import math
import threading
import time
from typing import Any

from .meteorology import relative_humidity_from_dew_point
from .net import polite_pause

CACHE_TTL_SECONDS = 900
FAILURE_TTL_SECONDS = 120
MAX_STATION_DISTANCE_KM = 150.0
STALE_OBSERVATION_MINUTES = 180
MAX_TAF_PERIODS = 6

try:  # avwx is optional; the app must keep working without it.
    from avwx import Metar, Taf
    from avwx.station import nearest as _nearest_station

    _HAVE_AVWX = True
except Exception:  # pragma: no cover - exercised via monkeypatched import failures
    Metar = None  # type: ignore[assignment]
    Taf = None  # type: ignore[assignment]
    _nearest_station = None
    _HAVE_AVWX = False

_CACHE: dict[tuple[float, float, bool], dict[str, Any]] = {}
_CACHE_LOCK = threading.Lock()
_BUILD_LOCK = threading.Lock()

_INHG_TO_HPA = 33.8638866667
_SM_TO_KM = 1.609344
_KT_TO_KMH = 1.852


# --------------------------------------------------------------------
# Small numeric helpers
# --------------------------------------------------------------------
def _num(value: Any) -> float | None:
    """Extract a finite float from an avwx ``Number`` (or plain value)."""
    if value is None:
        return None
    candidate = getattr(value, "value", value)
    try:
        result = float(candidate)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _iso(value: Any) -> str | None:
    """ISO-8601 string from an avwx timestamp / datetime, or None."""
    if value is None:
        return None
    dt = getattr(value, "dt", value)
    if isinstance(dt, _dt.datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        return dt.astimezone(_dt.timezone.utc).isoformat()
    return None


def _utcnow_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def _round(value: float | None, digits: int = 1) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


# --------------------------------------------------------------------
# Report normalisation
# --------------------------------------------------------------------
def _units_for(report: Any) -> tuple[str | None, str | None]:
    units = getattr(report, "units", None)
    return (
        getattr(units, "altimeter", None),
        getattr(units, "visibility", None),
    )


def _pressure_hpa(value: Any, unit: str | None) -> float | None:
    raw = _num(value)
    if raw is None or raw <= 0:
        return None
    if unit == "inHg":
        return raw * _INHG_TO_HPA
    return raw


def _visibility_km(value: Any, unit: str | None) -> float | None:
    raw = _num(value)
    if raw is None or raw < 0:
        return None
    if unit == "sm":
        return raw * _SM_TO_KM
    return raw / 1000.0


def _wind_kmh(value: Any) -> float | None:
    """avwx reports wind in knots regardless of the other units."""
    raw = _num(value)
    return None if raw is None else raw * _KT_TO_KMH


def _clouds(value: Any) -> list[dict[str, Any]]:
    layers: list[dict[str, Any]] = []
    for cloud in value or []:
        base = _num(getattr(cloud, "base", None))
        layers.append(
            {
                "type": getattr(cloud, "type", None),
                "base_ft": None if base is None else int(round(base * 100)),
                "modifier": getattr(cloud, "modifier", None),
                "repr": getattr(cloud, "repr", None),
            }
        )
    return layers


def _conditions(value: Any) -> list[str]:
    out: list[str] = []
    for code in value or []:
        label = getattr(code, "value", None)
        if label:
            out.append(str(label))
    return out


def _observation_from_metar(report: Any) -> dict[str, Any]:
    data = report.data
    alt_unit, vis_unit = _units_for(report)

    temperature_c = _num(getattr(data, "temperature", None))
    dewpoint_c = _num(getattr(data, "dewpoint", None))

    relative_humidity = _num(getattr(data, "relative_humidity", None))
    if relative_humidity is not None:
        relative_humidity *= 100.0  # avwx exposes a 0-1 fraction
        relative_humidity = _clamp(relative_humidity, 0.0, 100.0)
    elif temperature_c is not None and dewpoint_c is not None:
        relative_humidity = relative_humidity_from_dew_point(temperature_c, dewpoint_c)

    observed = getattr(data, "time", None)
    observed_at = _iso(observed)
    age_minutes: float | None = None
    dt = getattr(observed, "dt", None)
    if isinstance(dt, _dt.datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        age_minutes = max(
            0.0,
            (_dt.datetime.now(_dt.timezone.utc) - dt.astimezone(_dt.timezone.utc)).total_seconds()
            / 60.0,
        )

    return {
        "raw": getattr(report, "raw", None),
        "observed_at": observed_at,
        "observed_age_minutes": _round(age_minutes, 0),
        "stale": age_minutes is not None and age_minutes > STALE_OBSERVATION_MINUTES,
        "temperature_c": _round(temperature_c),
        "dewpoint_c": _round(dewpoint_c),
        "relative_humidity_pct": _round(relative_humidity),
        "wind_direction_deg": _round(_num(getattr(data, "wind_direction", None)), 0),
        "wind_speed_kmh": _round(_wind_kmh(getattr(data, "wind_speed", None))),
        "wind_gust_kmh": _round(_wind_kmh(getattr(data, "wind_gust", None))),
        "visibility_km": _round(_visibility_km(getattr(data, "visibility", None), vis_unit)),
        "pressure_hpa": _round(_pressure_hpa(getattr(data, "altimeter", None), alt_unit)),
        "flight_rules": getattr(data, "flight_rules", None),
        "clouds": _clouds(getattr(data, "clouds", None)),
        "conditions": _conditions(getattr(data, "wx_codes", None)),
        "remarks": getattr(data, "remarks", None),
    }


def _taf_period(period: Any, vis_unit: str | None) -> dict[str, Any]:
    return {
        "type": getattr(period, "type", None),
        "start": _iso(getattr(period, "start_time", None)),
        "end": _iso(getattr(period, "end_time", None)),
        "wind_direction_deg": _round(_num(getattr(period, "wind_direction", None)), 0),
        "wind_speed_kmh": _round(_wind_kmh(getattr(period, "wind_speed", None))),
        "wind_gust_kmh": _round(_wind_kmh(getattr(period, "wind_gust", None))),
        "visibility_km": _round(_visibility_km(getattr(period, "visibility", None), vis_unit)),
        "flight_rules": getattr(period, "flight_rules", None),
        "conditions": _conditions(getattr(period, "wx_codes", None)),
        "clouds": _clouds(getattr(period, "clouds", None)),
        "probability": _round(_num(getattr(period, "probability", None)), 0),
    }


def _taf_from_report(report: Any) -> dict[str, Any] | None:
    data = getattr(report, "data", None)
    if data is None:
        return None
    _alt_unit, vis_unit = _units_for(report)
    periods = [
        _taf_period(period, vis_unit)
        for period in (getattr(data, "forecast", None) or [])[:MAX_TAF_PERIODS]
    ]
    return {
        "raw": getattr(report, "raw", None),
        "issued_at": _iso(getattr(data, "time", None)),
        "valid_from": _iso(getattr(data, "start_time", None)),
        "valid_to": _iso(getattr(data, "end_time", None)),
        "periods": periods,
    }


def _station_dict(station: Any, distance_km: float | None) -> dict[str, Any]:
    return {
        "icao": getattr(station, "icao", None),
        "iata": getattr(station, "iata", None),
        "name": getattr(station, "name", None),
        "city": getattr(station, "city", None),
        "country": getattr(station, "country", None),
        "latitude": _round(_num(getattr(station, "latitude", None)), 4),
        "longitude": _round(_num(getattr(station, "longitude", None)), 4),
        "elevation_m": _round(_num(getattr(station, "elevation_m", None)), 0),
        "distance_km": _round(distance_km),
    }


# --------------------------------------------------------------------
# Result envelopes
# --------------------------------------------------------------------
def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "reason": reason,
        "source": "avwx (aviationweather.gov)",
        "fetched_at": _utcnow_iso(),
        "station": None,
        "observation": None,
        "taf": None,
    }


def _build_observation(
    latitude: float, longitude: float, include_taf: bool
) -> dict[str, Any]:
    if not _HAVE_AVWX or _nearest_station is None:
        return _unavailable("avwx is not installed")

    polite_pause("aviationweather.gov")
    info = _nearest_station(
        latitude,
        longitude,
        1,
        sends_reports=True,
        max_coord_distance=2.0,
    )
    if isinstance(info, list):
        info = info[0] if info else None
    if not info:
        return _unavailable("no reporting station found near these coordinates")

    station = info.get("station")
    distance_km = _num(info.get("kilometers"))
    if station is None:
        return _unavailable("station lookup returned no station object")
    if distance_km is not None and distance_km > MAX_STATION_DISTANCE_KM:
        return _unavailable(
            f"nearest reporting station is {distance_km:.0f} km away "
            f"(limit {MAX_STATION_DISTANCE_KM:.0f} km)"
        )

    code = (
        getattr(station, "icao", None)
        or getattr(station, "gps", None)
        or getattr(station, "iata", None)
    )
    if not code:
        return _unavailable("nearest station has no ICAO/IATA identifier")

    assert Metar is not None  # for type checkers; guarded by _HAVE_AVWX above
    metar = Metar(code)
    try:
        polite_pause("aviationweather.gov")
        metar.update()
    except Exception as exc:
        return _unavailable(f"METAR fetch failed for {code}: {type(exc).__name__}: {exc}")

    if getattr(metar, "data", None) is None:
        return _unavailable(f"no current METAR available for {code}")

    observation = _observation_from_metar(metar)
    taf_payload: dict[str, Any] | None = None
    if include_taf and Taf is not None:
        try:
            taf = Taf(code)
            polite_pause("aviationweather.gov")
            taf.update()
            taf_payload = _taf_from_report(taf)
        except Exception:
            taf_payload = None  # TAF is optional; never fail the observation over it

    return {
        "status": "success",
        "reason": None,
        "source": "avwx (aviationweather.gov)",
        "fetched_at": _utcnow_iso(),
        "station": _station_dict(station, distance_km),
        "observation": observation,
        "taf": taf_payload,
    }


# --------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------
def _coerce_coordinates(
    latitude: Any, longitude: Any
) -> tuple[float, float] | None:
    lat = _num(latitude)
    lon = _num(longitude)
    if lat is None or lon is None:
        return None
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        return None
    return lat, lon


def _cached_result(key: tuple[float, float, bool], now: float) -> dict[str, Any] | None:
    """Fresh cached copy for this key, or None."""
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
    if not cached:
        return None
    age = now - cached["timestamp"]
    if age >= cached["ttl"]:
        return None
    result = copy.deepcopy(cached["result"])
    result["cache"] = {
        "hit": True,
        "age_seconds": round(age, 1),
        "ttl_seconds": cached["ttl"],
    }
    return result


def fetch_live_observation(
    latitude: Any,
    longitude: Any,
    *,
    ttl: int = CACHE_TTL_SECONDS,
    force: bool = False,
    include_taf: bool = False,
) -> dict[str, Any]:
    """Return the nearest live METAR (and optional TAF) for a coordinate pair.

    The result is always a dict with ``status`` of ``"success"`` or
    ``"unavailable"``; it never raises for bad input or network problems.
    Successful and failed lookups are cached separately (failures briefly).

    TAFs are **opt-in** (``include_taf=True``) because they are a separate
    upstream request; the METAR alone answers almost every UI question.
    Concurrent callers are serialised, so a cold start performs one lookup.
    """
    coords = _coerce_coordinates(latitude, longitude)
    if coords is None:
        result = _unavailable("invalid coordinates")
        result["cache"] = {"hit": False, "age_seconds": 0.0, "ttl_seconds": 0}
        return result
    lat, lon = coords
    key = (round(lat, 2), round(lon, 2), bool(include_taf))

    if not force:
        cached = _cached_result(key, time.time())
        if cached is not None:
            return cached

    with _BUILD_LOCK:
        # Another thread/session may have filled the cache while we waited.
        if not force:
            cached = _cached_result(key, time.time())
            if cached is not None:
                return cached
        now = time.time()
        try:
            result = _build_observation(lat, lon, include_taf)
        except Exception as exc:  # never let an upstream/library bug crash the UI
            result = _unavailable(f"{type(exc).__name__}: {exc}")

        entry_ttl = ttl if result["status"] == "success" else min(ttl, FAILURE_TTL_SECONDS)
        result["cache"] = {"hit": False, "age_seconds": 0.0, "ttl_seconds": entry_ttl}
        with _CACHE_LOCK:
            _CACHE[key] = {
                "timestamp": now,
                "ttl": entry_ttl,
                "result": copy.deepcopy(result),
            }
    return result


def clear_live_observation_cache() -> None:
    """Drop all cached observations (used by tests and manual refresh)."""
    with _CACHE_LOCK:
        _CACHE.clear()


def observation_summary(result: dict[str, Any] | None) -> str:
    """One-line human summary suitable for a status caption."""
    if not result:
        return "No live station observation available."
    if result.get("status") != "success":
        return f"Live station observation unavailable: {result.get('reason') or 'unknown reason'}."
    station = result.get("station") or {}
    observation = result.get("observation") or {}
    icao = station.get("icao") or "station"
    name = station.get("name") or ""
    distance = station.get("distance_km")
    where = f"{icao} ({name})" if name else icao
    if distance is not None:
        where += f", {distance:.0f} km away"
    temp = observation.get("temperature_c")
    dew = observation.get("dewpoint_c")
    wind = observation.get("wind_speed_kmh")
    parts = [where]
    if temp is not None:
        parts.append(f"{temp:.0f} °C")
    if dew is not None:
        parts.append(f"dew {dew:.0f} °C")
    if wind is not None:
        parts.append(f"wind {wind:.0f} km/h")
    if observation.get("stale"):
        parts.append("stale report")
    return " · ".join(parts)


def observation_as_metar(result: dict[str, Any] | None) -> dict[str, Any]:
    """Flatten a live observation into the hybrid pipeline's METAR shape.

    The hybrid engine's residual nudging expects ``temperature_c``,
    ``dew_point_c``, ``pressure_hpa``, ``wind_speed_kmh``, ``wind_direction_deg``,
    ``observed_at``, ``age_minutes``, ``station``, ``distance_km`` and ``raw``.
    This adapter makes an avwx result a drop-in fallback for that layer.
    """
    if not result or result.get("status") != "success":
        return {
            "status": "unavailable",
            "reason": (result or {}).get("reason") or "no live observation",
            "source": (result or {}).get("source") or "avwx (aviationweather.gov)",
        }
    station = result.get("station") or {}
    observation = result.get("observation") or {}
    return {
        "status": "success",
        "station": station.get("icao") or station.get("name"),
        "name": station.get("name"),
        "latitude": station.get("latitude"),
        "longitude": station.get("longitude"),
        "distance_km": station.get("distance_km"),
        "observed_at": observation.get("observed_at"),
        "age_minutes": observation.get("observed_age_minutes"),
        "temperature_c": observation.get("temperature_c"),
        "dew_point_c": observation.get("dewpoint_c"),
        "pressure_hpa": observation.get("pressure_hpa"),
        "wind_speed_kmh": observation.get("wind_speed_kmh"),
        "wind_direction_deg": observation.get("wind_direction_deg"),
        "raw": observation.get("raw"),
        "source": "aviationweather.gov METAR (avwx decode)",
    }
