"""METAR (FM-15) decoding + encoding + live retrieval.

METAR is the WMO/ICAO aerodrome meteorological report.  This module
provides a pragmatic, student-oriented decoder (not a full WMO
validator), a simple encoder, and retrieval of **real** observations
from the U.S. NWS tgftp server (no API key).  METAR carries *real
station observations*, unlike Open-Meteo model estimates.
"""

from __future__ import annotations

import math
import re
from typing import Any

import requests

from .meteorology import safe_float
from .net import polite_get

METAR_FEED_URL = "https://tgftp.nws.noaa.gov/data/observations/metar/stations/{station}.TXT"
REQUEST_TIMEOUT_SECONDS = 20

# Weather phenomena (METAR w'w').
_WEATHER_DESCRIPTORS = {
    "MI": "shallow", "BC": "patches", "PR": "partial", "DR": "low drifting",
    "BL": "blowing", "SH": "showers", "TS": "thunderstorm", "FZ": "freezing",
}
_WEATHER_TYPES = {
    "DZ": "drizzle", "RA": "rain", "SN": "snow", "SG": "snow grains",
    "IC": "ice crystals", "PL": "ice pellets", "GR": "hail", "GS": "small hail/snow pellets",
    "UP": "unknown precipitation", "BR": "mist", "FG": "fog", "FU": "smoke",
    "VA": "volcanic ash", "DU": "dust", "SA": "sand", "HZ": "haze", "PY": "spray",
    "PO": "dust/sand whirls", "SQ": "squall", "FC": "funnel cloud/tornado/waterspout",
    "SS": "sandstorm", "DS": "duststorm",
}
_CLOUD_COVER = {
    "SKC": "sky clear", "CLR": "clear", "NSC": "no significant cloud",
    "NCD": "no cloud detected", "FEW": "few", "SCT": "scattered",
    "BKN": "broken", "OVC": "overcast", "VV": "vertical visibility (sky obscured)",
}

_WIND_RE = re.compile(r"^(?P<dir>\d{3}|VRB)(?P<speed>\d{2,3})(G(?P<gust>\d{2,3}))?(?P<unit>KT|MPS)$")
_WEATHER_RE = re.compile(
    r"^(?P<intensity>\+|-|VC)?(?P<descriptor>MI|BC|PR|DR|BL|SH|TS|FZ)?"
    r"(?P<types>(DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PY|PO|SQ|FC|SS|DS)*)$"
)
_TYPE_RE = re.compile(r"DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PY|PO|SQ|FC|SS|DS")
_SKY_RE = re.compile(r"^(?P<cover>SKC|CLR|NSC|NCD|FEW|SCT|BKN|OVC|VV)(?P<height>\d{3}|///)(?P<cloud>CB|TCU)?$")
_TEMP_RE = re.compile(r"^(?P<temp>M?\d{2})/(?P<dew>M?\d{2})?$")
_TIME_RE = re.compile(r"^\d{6}Z$")
_WIND_VAR_RE = re.compile(r"^\d{3}V\d{3}$")
_US_VIS_RE = re.compile(r"^(?P<m>M)?(?P<int>\d+)((/(?P<den>\d+))|(\.(?P<frac>\d+)))?SM$")
_COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def _clean(message: str) -> str:
    return message.strip().rstrip("=").strip()


def _maybe_negative(token: str | None) -> float | None:
    if token in (None, "", "/", "//", "///"):
        return None
    neg = token.startswith("M")
    digits = token[1:] if neg else token
    value = safe_float(digits)
    if value is None:
        return None
    return -value if neg else value


def _hg_in_to_hpa(inhg: float) -> float:
    return inhg * 33.8638866667


def _cardinal(deg: float) -> str:
    return _COMPASS[int(round((deg % 360) / 22.5)) % 16]


def _rh_from_t_td(temp_c: float, dew_c: float) -> float:
    def es(t: float) -> float:
        return 6.112 * math.exp((17.62 * t) / (243.12 + t))
    es_t = es(temp_c)
    return 0.0 if es_t <= 0 else max(0.0, min(100.0, 100.0 * es(dew_c) / es_t))


def _parse_us_visibility(tok: str) -> tuple[Any, float | None]:
    """Parse US statute-mile visibility tokens -> (vis_sm, vis_m)."""
    body = tok.strip()
    if body == "P6SM":
        return (">6", 10000.0)
    if body == "M1/4SM":
        return ("<1/4", 400.0)
    m = _US_VIS_RE.match(body)
    if not m:
        return (body.replace("SM", ""), None)
    lessthan = bool(m.group("m"))
    integer = float(m.group("int") or 0)
    miles = integer
    if m.group("den"):  # N/D form, possibly combined with integer part
        den = float(m.group("den")) or 1.0
        num = float(m.group("int") or 0)
        # If 'int' was actually the numerator of the fraction (e.g. 1/2SM),
        # and there's no separate whole number, treat it as num/den.
        miles = num / den
    elif m.group("frac"):
        miles = integer + float(m.group("frac"))
    if lessthan:
        label = f"M{m.group('int')}"
        return (label, miles * 1609.344)
    return (miles, miles * 1609.344)


def _weather_text(intensity: str | None, descriptor: str | None, types: list[str]) -> str:
    parts = []
    if intensity == "light":
        parts.append("light")
    elif intensity == "heavy":
        parts.append("heavy")
    elif intensity == "vicinity":
        parts.append("in vicinity")
    if descriptor:
        parts.append(_WEATHER_DESCRIPTORS.get(descriptor, descriptor))
    parts.extend(_WEATHER_TYPES.get(t, t) for t in types)
    return " ".join(parts)


def decode_metar(message: str) -> dict:
    """Decode a METAR string into a structured dictionary (partial)."""
    raw = _clean(message)
    result: dict[str, Any] = {
        "raw": raw, "format": "METAR", "type": None, "station": None,
        "observation_time_utc": None, "day": None, "hour": None, "minute": None,
        "automatic": False, "corrected": False,
        "wind_direction_deg": None, "wind_direction_cardinal": None,
        "wind_speed_kt": None, "wind_speed_ms": None, "wind_speed_kmh": None,
        "wind_gust_kt": None, "wind_variable": False, "wind_variability": None,
        "visibility_m": None, "visibility_sm": None, "cavok": False,
        "weather": [], "weather_raw": [],
        "clouds": [], "sky_clear": False, "vertical_visibility_ft": None,
        "temperature_c": None, "dew_point_c": None, "relative_humidity_pct": None,
        "altimeter_inhg": None, "altimeter_hpa": None, "qnh_hpa": None,
        "sea_level_pressure_hpa": None, "precise_temperature_c": None, "precise_dew_point_c": None,
        "remarks_raw": None,
        "notes": "Partial decode for study; not full WMO validation.",
    }
    if not raw:
        return result

    main, _, remarks = raw.partition(" RMK ")
    result["remarks_raw"] = remarks or None

    tokens = main.split()
    n = len(tokens)
    idx = 0

    if idx < n and tokens[idx] in ("METAR", "SPECI"):
        result["type"] = tokens[idx]; idx += 1
    else:
        result["type"] = "METAR"

    while idx < n and tokens[idx] in ("AUTO", "COR", "NIL"):
        if tokens[idx] == "AUTO":
            result["automatic"] = True
        elif tokens[idx] == "COR":
            result["corrected"] = True
        idx += 1

    if idx < n and re.fullmatch(r"[A-Z]{4}", tokens[idx]):
        result["station"] = tokens[idx]; idx += 1

    if idx < n and _TIME_RE.match(tokens[idx]):
        t = tokens[idx]
        day, hour, minute = int(t[0:2]), int(t[2:4]), int(t[4:6])
        result.update(day=day, hour=hour, minute=minute,
                      observation_time_utc=f"{day:02d} {hour:02d}:{minute:02d} UTC")
        idx += 1

    while idx < n and tokens[idx] in ("AUTO", "COR"):
        if tokens[idx] == "AUTO":
            result["automatic"] = True
        elif tokens[idx] == "COR":
            result["corrected"] = True
        idx += 1

    while idx < n:
        tok = tokens[idx]

        m = _WIND_RE.match(tok)
        if m:
            unit = m.group("unit")
            factor = 1.0 if unit == "KT" else 1.943844  # MPS -> knots
            speed = float(m.group("speed")) * factor
            gust = float(m.group("gust")) * factor if m.group("gust") else None
            direction = m.group("dir")
            result["wind_variable"] = direction == "VRB"
            result["wind_direction_deg"] = None if direction == "VRB" else int(direction)
            result["wind_direction_cardinal"] = None if direction == "VRB" else _cardinal(int(direction))
            result["wind_speed_kt"] = round(speed, 1)
            result["wind_speed_ms"] = round(speed * 0.514444, 2)
            result["wind_speed_kmh"] = round(speed * 1.852, 2)
            result["wind_gust_kt"] = None if gust is None else round(gust, 1)
            idx += 1
            if idx < n and _WIND_VAR_RE.match(tokens[idx]):
                result["wind_variability"] = tokens[idx]; idx += 1
            continue

        if tok == "CAVOK":
            result["cavok"] = True; result["visibility_m"] = 10000; idx += 1; continue

        if tok.isdigit() and len(tok) == 4:
            result["visibility_m"] = int(tok); idx += 1; continue

        # US visibility, incl. two-token "1 1/2SM".
        if tok == "P6SM" or tok == "M1/4SM" or tok.endswith("SM"):
            vis_sm, vis_m = _parse_us_visibility(tok)
            result["visibility_sm"] = vis_sm; result["visibility_m"] = vis_m; idx += 1; continue
        if tok.isdigit() and len(tok) <= 2 and idx + 1 < n and tokens[idx + 1].endswith("SM"):
            combined = f"{tok} {tokens[idx + 1]}"
            # reconstruct whole + fraction
            frac_tok = tokens[idx + 1]
            frac_sm, frac_m = _parse_us_visibility(frac_tok)
            whole = float(tok)
            result["visibility_sm"] = whole + (frac_sm if isinstance(frac_sm, (int, float)) else 0)
            result["visibility_m"] = (whole + (frac_sm if isinstance(frac_sm, (int, float)) else 0)) * 1609.344
            idx += 2; continue

        sm = _SKY_RE.match(tok)
        if sm:
            cover = sm.group("cover")
            height_raw = sm.group("height")
            height_ft = None if height_raw in (None, "///") else int(height_raw) * 100
            if cover == "VV":
                result["vertical_visibility_ft"] = height_ft
            elif cover in ("SKC", "CLR", "NSC", "NCD"):
                result["sky_clear"] = True
            result["clouds"].append({
                "cover": cover, "cover_meaning": _CLOUD_COVER.get(cover, cover),
                "base_ft": height_ft, "cloud": sm.group("cloud"),
            })
            idx += 1; continue

        if _WEATHER_RE.match(tok) and tok and not _SKY_RE.match(tok):
            intensity = None; body = tok
            if body.startswith("VC"):
                intensity = "vicinity"; body = body[2:]
            elif body.startswith("+"):
                intensity = "heavy"; body = body[1:]
            elif body.startswith("-"):
                intensity = "light"; body = body[1:]
            descriptor = None
            for d in _WEATHER_DESCRIPTORS:
                if body.startswith(d):
                    descriptor = d; body = body[len(d):]; break
            types = _TYPE_RE.findall(body)
            result["weather_raw"].append(tok)
            result["weather"].append({
                "raw": tok, "intensity": intensity, "descriptor": descriptor,
                "descriptor_meaning": _WEATHER_DESCRIPTORS.get(descriptor),
                "types": types, "meanings": [_WEATHER_TYPES.get(t, t) for t in types],
                "text": _weather_text(intensity, descriptor, types),
            })
            idx += 1; continue

        tm = _TEMP_RE.match(tok)
        if tm and "/" in tok:
            temp = _maybe_negative(tm.group("temp"))
            dew = _maybe_negative(tm.group("dew"))
            result["temperature_c"] = temp; result["dew_point_c"] = dew
            if temp is not None and dew is not None:
                result["relative_humidity_pct"] = round(_rh_from_t_td(temp, dew), 1)
            idx += 1; continue

        if tok.startswith("A") and tok[1:].isdigit() and len(tok) == 5:
            inhg = int(tok[1:]) / 100.0
            result["altimeter_inhg"] = inhg; result["altimeter_hpa"] = round(_hg_in_to_hpa(inhg), 1)
            idx += 1; continue
        if tok.startswith("Q") and tok[1:].isdigit() and len(tok) == 5:
            result["qnh_hpa"] = int(tok[1:]); idx += 1; continue

        idx += 1

    if remarks:
        _parse_remarks(remarks, result)

    return result


def _parse_remarks(remarks: str, result: dict) -> None:
    for tok in remarks.split():
        if tok.startswith("SLP") and tok[3:].isdigit() and len(tok[3:]) == 3:
            three = int(tok[3:])
            value = (10000 + three if three < 500 else 9000 + three) / 10.0
            result["sea_level_pressure_hpa"] = value
        elif tok.startswith("T") and len(tok) == 9 and tok[1:].isdigit():
            temp = int(tok[2:5]) / 10.0 * (-1 if tok[1] == "1" else 1)
            dew = int(tok[6:9]) / 10.0 * (-1 if tok[5] == "1" else 1)
            result["precise_temperature_c"] = temp; result["precise_dew_point_c"] = dew


def encode_metar(
    station: str,
    observation_time_utc: Any,
    wind_direction_deg: int | None,
    wind_speed_kt: float,
    temperature_c: float,
    dew_point_c: float,
    visibility_m: int = 9999,
    wind_gust_kt: float | None = None,
    clouds: list[tuple[str, int]] | None = None,
    altimeter_hpa: float | None = None,
    altimeter_inhg: float | None = None,
    automatic: bool = False,
    remarks: str | None = None,
) -> str:
    """Build a basic METAR string from observed values."""
    station = station.strip().upper()
    if not re.fullmatch(r"[A-Z]{4}", station):
        raise ValueError("Station must be a 4-letter ICAO identifier.")

    if hasattr(observation_time_utc, "strftime"):
        time_str = observation_time_utc.strftime("%d%H%MZ")
    else:
        time_str = str(observation_time_utc)

    wind_dir = "VRB" if wind_direction_deg is None else f"{int(round(wind_direction_deg / 10) * 10) % 360:03d}"
    wind = f"{wind_dir}{int(round(wind_speed_kt)):02d}"
    if wind_gust_kt is not None:
        wind += f"G{int(round(wind_gust_kt)):02d}"
    wind += "KT"

    def fmt_temp(t: float) -> str:
        return f"M{abs(int(round(t))):02d}" if t < 0 else f"{int(round(t)):02d}"

    parts = ["METAR", station, time_str]
    if automatic:
        parts.append("AUTO")
    parts.append(wind)
    parts.append(f"{min(int(visibility_m), 9999):04d}")
    if clouds:
        for cover, base_ft in clouds:
            parts.append(f"{cover}{int(round(base_ft / 100)):03d}")
    else:
        parts.append("SKC")
    parts.append(f"{fmt_temp(temperature_c)}/{fmt_temp(dew_point_c)}")

    if altimeter_hpa is not None:
        parts.append(f"Q{int(round(altimeter_hpa)):04d}")
    elif altimeter_inhg is not None:
        parts.append(f"A{int(round(altimeter_inhg * 100)):04d}")

    message = " ".join(parts)
    if remarks:
        message += f" RMK {remarks}"
    return message


def fetch_live_metar(station_id: str) -> dict:
    """Fetch the latest real METAR for an ICAO station from U.S. NWS."""
    station = station_id.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{4}", station):
        return {"status": "unavailable", "reason": "Station must be a 4-character ICAO identifier."}
    try:
        response = polite_get(METAR_FEED_URL.format(station=station), timeout=REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
        text = response.text.strip()
        if not text:
            return {"status": "unavailable", "reason": "No METAR returned."}
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        message = lines[-1].rstrip("=").strip()
        retrieved_line = lines[0] if len(lines) >= 2 else None
        return {
            "status": "success",
            "source": "U.S. NWS tgftp (real station observation)",
            "data_type": "station_observation",
            "retrieved_line": retrieved_line,
            "message": message,
            "decoded": decode_metar(message),
        }
    except requests.Timeout:
        return {"status": "unavailable", "reason": "Request timed out."}
    except requests.RequestException as error:
        return {"status": "unavailable", "reason": f"Network error: {error}"}
