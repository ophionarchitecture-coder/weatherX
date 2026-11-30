"""Generate a METAR / SYNOP meteorological code **for a location**.

Priority (honest):
  1. **Real station observation** at/near the location (live METAR from
     U.S. NWS; real SYNOP from OGIMET for a WMO station id).
  2. **Real observations you provide** -> encoded with our encoders.
  3. **Clearly-labelled synthetic DRAFT** built from best-available
     model estimates (Open-Meteo) — **not** an official observation.
  4. **ASK** — if there is no real station and no data, return
     ``mode="needs_input"`` listing exactly what is missing.

We never silently encode model data as a real station observation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .metar import decode_metar, encode_metar, fetch_live_metar
from .meteorology import kmh_to_knots, safe_float
from .ogimet import fetch_real_synop_ogimet
from .synop import decode_synop, encode_synop_core

HONESTY_NOTE = (
    "Synthetic/draft output is built from model estimates and is NOT a real "
    "station observation or an official transmittable WMO report. Real-station "
    "paths use genuine observations. Partial encoding; not full WMO validation."
)


def _oktas_from_cover(cloud_cover_pct: Any) -> int:
    value = safe_float(cloud_cover_pct)
    if value is None:
        return 0
    return max(0, min(8, int(round(value / 12.5))))


def _result(fmt: str, **kw) -> dict:
    base = {
        "format": fmt, "mode": None, "code": None, "decoded": None,
        "source": None, "data_type": None, "real_data": False,
        "missing": [], "ask": None, "honesty": HONESTY_NOTE, "notes": None,
    }
    base.update(kw)
    return base


# --------------------------------------------------------------------
# METAR for location
# --------------------------------------------------------------------
def generate_metar_for_location(
    latitude: float | None,
    longitude: float | None,
    *,
    station: str | None = None,
    obs: dict | None = None,
    model_current: dict | None = None,
    obs_time_utc: datetime | str | None = None,
) -> dict:
    """Generate a METAR for a location (real station > provided obs > draft > ask)."""
    station = (station or "").strip().upper() or None

    # 1) Real live METAR from a real station.
    if station and obs is None:
        live = fetch_live_metar(station)
        if live.get("status") == "success":
            return _result(
                "METAR", mode="real_station", code=live["message"], decoded=live["decoded"],
                source=live["source"], data_type="station_observation", real_data=True,
            )

    time_str = _metar_time(obs_time_utc)

    # 2) Real observations provided by the user -> encode.
    if station and obs:
        try:
            code = encode_metar(
                station=station, observation_time_utc=time_str,
                wind_direction_deg=_int(obs.get("wind_direction_deg")),
                wind_speed_kt=safe_float(obs.get("wind_speed_kt")) or 0.0,
                temperature_c=safe_float(obs.get("temperature_c")) if safe_float(obs.get("temperature_c")) is not None else 0.0,
                dew_point_c=safe_float(obs.get("dew_point_c")) if safe_float(obs.get("dew_point_c")) is not None else 0.0,
                visibility_m=int(obs.get("visibility_m", 9999)),
                wind_gust_kt=safe_float(obs.get("wind_gust_kt")),
                clouds=obs.get("clouds"), altimeter_hpa=safe_float(obs.get("altimeter_hpa")),
            )
            return _result("METAR", mode="encoded_real_obs", code=code, decoded=decode_metar(code),
                           source="user-provided observations", data_type="station_observation", real_data=True)
        except ValueError as error:
            return _result("METAR", mode="needs_input", missing=["valid observation values"],
                           ask=str(error), notes=f"Could not encode provided obs: {error}")

    # 3) Synthetic draft from model data (only if we have a station id to tag it).
    model = model_current or {}
    has_model = any(safe_float(model.get(k)) is not None for k in ("temperature_2m", "dew_point_2m"))
    if station and has_model:
        temp = safe_float(model.get("temperature_2m")) or 0.0
        dew = safe_float(model.get("dew_point_2m"))
        if dew is None or dew > temp:
            dew = temp - 2.0  # keep Td <= T for a *draft* only
        wind_kmh = safe_float(model.get("wind_speed_10m")) or 0.0
        code = encode_metar(
            station=station, observation_time_utc=time_str,
            wind_direction_deg=_int(model.get("wind_direction_10m")),
            wind_speed_kt=kmh_to_knots(wind_kmh), temperature_c=temp, dew_point_c=dew,
            visibility_m=9999, wind_gust_kt=kmh_to_knots(safe_float(model.get("wind_gusts_10m")) or wind_kmh),
            clouds=[("BKN", 3000)] if _oktas_from_cover(model.get("cloud_cover")) >= 5 else None,
            altimeter_hpa=safe_float(model.get("pressure_msl")) or safe_float(model.get("surface_pressure")),
        )
        return _result(
            "METAR", mode="synthetic_draft", code=code, decoded=decode_metar(code),
            source="Open-Meteo model estimate (draft)", data_type="model_estimate", real_data=False,
            notes="Synthetic draft; NOT a real observation. Verify before any use.",
        )

    # 4) No real station + no data -> ASK.
    missing = _missing_for_metar(station, has_model)
    return _result(
        "METAR", mode="needs_input", missing=missing,
        ask=("No real station at this location and no observations to encode. "
             "Provide a 4-letter ICAO station id, or real observation values "
             "(temperature, dew point, wind, visibility, clouds, pressure)."),
        notes=f"Location has no detected station. (lat={latitude}, lon={longitude})",
    )


def _missing_for_metar(station: str | None, has_model: bool) -> list[str]:
    missing = []
    if not station:
        missing.append("4-letter ICAO station identifier (no real station detected here)")
    if not has_model:
        missing.append("observation values: temperature_c, dew_point_c, wind_direction_deg, wind_speed_kt, "
                       "visibility_m, clouds, altimeter_hpa/QNH")
    return missing


# --------------------------------------------------------------------
# SYNOP for location
# --------------------------------------------------------------------
def generate_synop_for_location(
    latitude: float | None,
    longitude: float | None,
    *,
    wmo_station_id: str | None = None,
    obs: dict | None = None,
    model_current: dict | None = None,
    obs_time_utc: datetime | None = None,
    wind_indicator: int = 4,
    cloud_oktas: int | None = None,
) -> dict:
    """Generate a partial SYNOP for a location (real station > provided obs > draft > ask)."""
    wmo = (wmo_station_id or "").strip() or None

    # 1) Real SYNOP from a real WMO station (OGIMET).
    if wmo and obs is None:
        real = fetch_real_synop_ogimet(wmo)
        if real.get("status") == "success":
            return _result(
                "SYNOP", mode="real_station", code=real["message"], decoded=decode_synop(real["message"]),
                source=real["source"], data_type="station_observation", real_data=True,
            )

    # 2) Real observations provided -> encode.
    if wmo and obs:
        try:
            code = _encode_synop(wmo, obs, obs_time_utc or datetime.now(timezone.utc), wind_indicator, cloud_oktas)
            return _result("SYNOP", mode="encoded_real_obs", code=code, decoded=decode_synop(code),
                           source="user-provided observations", data_type="station_observation", real_data=True)
        except ValueError as error:
            return _result("SYNOP", mode="needs_input", missing=["valid observation values"],
                           ask=str(error), notes=f"Could not encode provided obs: {error}")

    # 3) Synthetic draft from model data (requires a WMO id to tag it).
    model = model_current or {}
    has_model = any(safe_float(model.get(k)) is not None for k in ("temperature_2m", "dew_point_2m"))
    if wmo and has_model:
        temp = safe_float(model.get("temperature_2m")) or 0.0
        dew = safe_float(model.get("dew_point_2m"))
        if dew is None or dew > temp:
            dew = temp - 2.0
        wind_kmh = safe_float(model.get("wind_speed_10m")) or 0.0
        oktas = cloud_oktas if cloud_oktas is not None else _oktas_from_cover(model.get("cloud_cover"))
        draft_obs = {
            "temperature_c": temp, "dew_point_c": dew,
            "wind_direction_deg": _int(model.get("wind_direction_10m")) or 0,
            "wind_speed_kt": kmh_to_knots(wind_kmh),
        }
        try:
            code = _encode_synop(wmo, draft_obs, obs_time_utc or datetime.now(timezone.utc), wind_indicator, oktas)
            return _result(
                "SYNOP", mode="synthetic_draft", code=code, decoded=decode_synop(code),
                source="Open-Meteo model estimate (draft)", data_type="model_estimate", real_data=False,
                notes="Synthetic draft; NOT a real observation; NOT operational SYNOP. Pressure/ww omitted (partial).",
            )
        except ValueError as error:
            return _result("SYNOP", mode="needs_input", missing=["valid observation values"], ask=str(error))

    # 4) No real station + no data -> ASK.
    return _result(
        "SYNOP", mode="needs_input",
        missing=_missing_for_synop(wmo, has_model),
        ask=("No real WMO station at this location and no observations to encode. "
             "Provide a verified 5-digit WMO station id, or real station observations "
             "(temperature, dew point, wind, cloud oktas) at a synoptic hour (00/06/12/18 UTC)."),
        notes=f"Location has no detected station. (lat={latitude}, lon={longitude})",
    )


def _encode_synop(wmo, obs, obs_time, wind_indicator, cloud_oktas) -> str:
    temp = safe_float(obs.get("temperature_c"))
    dew = safe_float(obs.get("dew_point_c"))
    return encode_synop_core(
        station_id=wmo, observation_time=obs_time, wind_indicator=wind_indicator,
        cloud_oktas=cloud_oktas if cloud_oktas is not None else int(obs.get("cloud_oktas", 0)),
        wind_direction=_int(obs.get("wind_direction_deg")) or 0,
        wind_speed_knots=safe_float(obs.get("wind_speed_kt")) or 0.0,
        temperature_c=temp if temp is not None else 0.0,
        dew_point_c=dew if dew is not None else (temp - 2.0 if temp is not None else 0.0),
    )


def _missing_for_synop(wmo: str | None, has_model: bool) -> list[str]:
    missing = []
    if not wmo:
        missing.append("verified 5-digit WMO station identifier (no real station detected here)")
    if not has_model:
        missing.append("observation values: temperature_c, dew_point_c, wind_direction_deg, wind_speed_kt, "
                       "cloud_oktas (0-8); UTC observation time at a synoptic hour")
    return missing


def _metar_time(obs_time_utc: datetime | str | None) -> str:
    if isinstance(obs_time_utc, datetime):
        return obs_time_utc.astimezone(timezone.utc).strftime("%d%H%MZ")
    if isinstance(obs_time_utc, str) and obs_time_utc:
        return obs_time_utc
    return datetime.now(timezone.utc).strftime("%d%H%MZ")


def _int(value: Any) -> int | None:
    f = safe_float(value)
    return None if f is None else int(round(f))
