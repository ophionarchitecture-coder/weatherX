"""Partial SYNOP (FM-12) core-sequence encoder + teaching breakdown.

This is intentionally a *partial* encoder.  It produces the mandatory
header plus temperature/dew-point groups:

    AAXX YYGGiw IIiii Nddff 1snTTT 2snTdTdTd

It does **not** build the mandatory iRixhVV group, section 1/2/3/4/5
groups, or national quality checks, and must not be transmitted as an
official observation.  WMO rounding (round half up) is used.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

# Wind indicator iw.
WIND_INDICATOR_ESTIMATED = 3  # estimated wind speed, knots
WIND_INDICATOR_MEASURED = 4   # anemometer-measured wind speed, knots
SUPPORTED_WIND_INDICATORS = (WIND_INDICATOR_ESTIMATED, WIND_INDICATOR_MEASURED)

TEMP_LIMIT_C = 99.9
STATION_ID_LENGTH = 5
SYNOP_GROUPS_OMITTED = [
    "iRixhVV (mandatory: rain indicator, visibility)",
    "Section 1 remaining groups (3P0P0P0P0, 4PPPP, 5appp, ...)",
    "Section 2 (past weather, clouds, recent weather)",
    "Section 3 (ground state, temperatures, sunshine, precipitation)",
    "Section 4 (cloud layers)",
    "Section 5 (national/local and marine groups)",
    "National quality-control and transmission conventions",
]


def _round_half_up(value: float) -> int:
    """WMO-style rounding to nearest integer, halves up (away from zero handled by caller)."""
    return int(math.floor(value + 0.5))


def validate_station_id(station_id: str) -> str:
    """Require exactly five digits (WMO block/station ``IIiii``)."""
    station_id = station_id.strip()
    if not station_id.isdigit() or len(station_id) != STATION_ID_LENGTH:
        raise ValueError("Station ID must contain exactly five digits.")
    return station_id


def encode_temperature_group(temperature: float, prefix: int) -> str:
    """``sn TTT`` group; ``prefix`` 1 = air temp, 2 = dew point.

    ``sn`` = 1 if negative else 0; TTT = |T| in tenths of °C, 3 digits.
    """
    if not -TEMP_LIMIT_C <= temperature <= TEMP_LIMIT_C:
        raise ValueError("Temperature is outside supported range.")
    value = _round_half_up(abs(temperature) * 10)
    sign = 1 if temperature < 0 else 0
    return f"{prefix}{sign}{value:03d}"


def encode_synop_core(
    station_id: str,
    observation_time: datetime,
    wind_indicator: int,
    cloud_oktas: int,
    wind_direction: int,
    wind_speed_knots: float,
    temperature_c: float,
    dew_point_c: float,
) -> str:
    """Create a PARTIAL SYNOP core sequence (see module docstring)."""
    station_id = validate_station_id(station_id)

    if observation_time.tzinfo is None:
        raise ValueError("Observation time must include a timezone.")
    if wind_indicator not in SUPPORTED_WIND_INDICATORS:
        raise ValueError("Wind indicator must be 3 or 4.")
    if not 0 <= cloud_oktas <= 8:
        raise ValueError("Cloud amount must be between 0 and 8 oktas.")
    if not 0 <= wind_direction <= 360:
        raise ValueError("Wind direction must be between 0 and 360 degrees.")
    if wind_speed_knots < 0:
        raise ValueError("Wind speed cannot be negative.")
    if not -TEMP_LIMIT_C <= temperature_c <= TEMP_LIMIT_C:
        raise ValueError("Temperature is outside supported range.")
    if not -TEMP_LIMIT_C <= dew_point_c <= TEMP_LIMIT_C:
        raise ValueError("Dew point is outside supported range.")
    if dew_point_c > temperature_c:
        raise ValueError("Dew point cannot exceed air temperature.")

    obs = observation_time.astimezone(timezone.utc)

    # This helper expects an observation already at a synoptic hour
    # (typically 00/06/12/18 UTC); it does not round the time.
    yyg = f"{obs.day:02d}{obs.hour:02d}{wind_indicator}"

    dd = _round_half_up(wind_direction / 10)  # tens of degrees
    if dd >= 36:
        dd = 36  # 360° -> 36; calm/variable conventions not modelled
    ff = _round_half_up(wind_speed_knots)
    if ff > 99:
        raise ValueError("Wind speed exceeds the two-digit group limit.")

    nddff = f"{cloud_oktas}{dd:02d}{ff:02d}"
    temperature_group = encode_temperature_group(temperature_c, 1)
    dew_point_group = encode_temperature_group(dew_point_c, 2)

    return (
        f"AAXX {yyg} {station_id} "
        f"{nddff} {temperature_group} {dew_point_group}"
    )


def synop_breakdown(sequence: str) -> list[dict[str, str]]:
    """Decode the common header and core groups from a SYNOP report."""
    groups = sequence.strip().rstrip("=").split()
    try:
        start = groups.index("AAXX")
    except ValueError as error:
        raise ValueError("SYNOP report must start with the AAXX land-report marker.") from error

    groups = groups[start:]
    if len(groups) < 6:
        raise ValueError("SYNOP report is missing required header or temperature groups.")

    yyg, station = groups[1], groups[2]
    if not re.fullmatch(r"\d{5}", yyg):
        raise ValueError("SYNOP YYGGiw group must contain five digits.")
    validate_station_id(station)

    wind_index = None
    temperature_group = None
    dew_group = None
    for index, group in enumerate(groups[3:], start=3):
        if not re.fullmatch(r"\d{5}", group) or not group[0] <= "8":
            continue
        following = groups[index + 1:]
        candidate_temperature = next((item for item in following if re.fullmatch(r"1[01]\d{3}", item)), None)
        candidate_dew = next((item for item in following if re.fullmatch(r"2[01]\d{3}", item)), None)
        if candidate_temperature and candidate_dew:
            wind_index = index
            temperature_group = candidate_temperature
            dew_group = candidate_dew
            break
    if wind_index is None or temperature_group is None or dew_group is None:
        raise ValueError("SYNOP report must include air-temperature and dew-point groups.")
    wind_group = groups[wind_index]

    yy, gg, iw = yyg[:2], yyg[2:4], yyg[4]
    n, dd, ff = wind_group[0], wind_group[1:3], wind_group[3:5]

    def decode_temp(group: str) -> str:
        value = int(group[2:5]) / 10.0
        if group[1] == "1":
            value = -value
        return f"{value:.1f} °C"

    decoded = [
        {"group": "AAXX", "name": "AAXX", "meaning": "Land surface synoptic report (FM-12 SYNOP)"},
        {"group": yyg, "name": "YYGGiw", "meaning": f"Day {yy}, {gg}:00 UTC; wind indicator iw={iw}"},
        {"group": station, "name": "IIiii", "meaning": "WMO station identifier"},
    ]

    visibility_group = next((group for group in groups[3:wind_index] if re.fullmatch(r"\d{5}", group)), None)
    if visibility_group:
        decoded.append({
            "group": visibility_group,
            "name": "iRixhVV",
            "meaning": f"Precipitation/visibility indicators; coded visibility VV={visibility_group[3:]}",
        })

    decoded.extend([
        {
            "group": wind_group,
            "name": "Nddff",
            "meaning": (
                f"Total cloud N={n} oktas; wind from {int(dd) * 10}° "
                f"(dd={dd}); speed {int(ff)} knots"
            ),
        },
        {"group": temperature_group, "name": "1snTTT", "meaning": f"Air temperature {decode_temp(temperature_group)}"},
        {"group": dew_group, "name": "2snTdTdTd", "meaning": f"Dew point {decode_temp(dew_group)}"},
    ])
    return decoded


# --------------------------------------------------------------------
# Structured partial decoder (tolerant of real FM-12 messages)
# --------------------------------------------------------------------
_SECTION_MARKERS = {"222", "333", "444", "555"}


def _is_missing(token: str) -> bool:
    return token in ("", "/", "//", "///", "////", "/////", "//////")


def _decode_sn_temperature(group: str) -> float | None:
    """1snTTT / 2snTdTdTd -> °C."""
    if len(group) != 5 or not group[1:].isdigit():
        return None
    value = int(group[2:5]) / 10.0
    return -value if group[1] == "1" else value


def _decode_pressure_tenths(pppp: str) -> float | None:
    """WMO pressure in tenths hPa, omitted leading digit -> hPa.

    ``PPPP`` 4 digits; reconstruct thousands: if it starts with 9 the
    pressure is <1000 hPa (value already 4-digit 9xxx); otherwise
    prepend 10000 (numeric). e.g. '0165'->1016.5, '9998'->999.8,
    '0134'->1013.4.
    """
    if len(pppp) != 4 or not pppp.isdigit():
        return None
    p = int(pppp)
    full_tenths = p if pppp[0] == "9" else 10000 + p
    return full_tenths / 10.0


def decode_synop(message: str) -> dict:
    """Partially decode a real FM-12 SYNOP message into structured data.

    Tolerant of missing ``//`` values, optional iRixhVV, additional
    section-1 groups, and ``333``/``444``/``555`` sections (kept raw).
    Not a complete WMO validator.
    """
    raw = message.strip().rstrip("=").strip()
    tokens = [t for t in raw.replace("=", " ").split() if t]

    result: dict[str, Any] = {
        "raw": raw, "format": "SYNOP", "report_type": None,
        "station_id": None, "day": None, "hour_utc": None, "wind_indicator": None,
        "cloud_oktas": None, "cloud_oktas_meaning": None,
        "wind_direction_deg": None, "wind_speed_knots": None, "wind_variable": False,
        "temperature_c": None, "dew_point_c": None,
        "station_pressure_hpa": None, "sea_level_pressure_hpa": None,
        "pressure_tendency": None, "pressure_change_hpa": None,
        "precipitation_mm": None, "present_weather_ww": None,
        "past_weather_w1": None, "past_weather_w2": None,
        "iRixhVV": None, "section1_extra": [],
        "sections": {}, "notes": "Partial decode for study; not full WMO validation.",
    }
    if not tokens:
        return result

    # Strip any leading metadata (e.g. OGIMET CSV prefix) before the report marker.
    for marker in ("AAXX", "BBXX", "CCXX"):
        if marker in tokens:
            tokens = tokens[tokens.index(marker):]
            break

    if tokens and tokens[0] in ("AAXX", "BBXX", "CCXX"):
        result["report_type"] = tokens[0]
        tokens = tokens[1:]

    # Split sections.
    main_tokens: list[str] = []
    current = main_tokens
    for tok in tokens:
        if tok in _SECTION_MARKERS:
            current = result["sections"].setdefault(tok, [])
            result["sections"].setdefault(tok, current)
            continue
        current.append(tok)

    if not main_tokens:
        return result

    # YYGGiw (tolerant of '/').
    yyg = main_tokens[0] if main_tokens else ""
    result["day"] = _two_digits(yyg[0:2])
    result["hour_utc"] = _two_digits(yyg[2:4])
    if len(yyg) >= 5 and yyg[4] != "/":
        result["wind_indicator"] = yyg[4]

    # IIiii station id.
    if len(main_tokens) >= 2 and not _is_missing(main_tokens[1]):
        result["station_id"] = main_tokens[1]

    section1 = main_tokens[2:]
    consumed: set[int] = set()

    # --- Locate temperature / dew-point groups (disambiguate by ORDER). ---
    dew_idx = _find_pattern(section1, r"2[01]\d{3}")
    temp_idx = None
    # 1snTTT immediately precedes 2snTdTdTd in FM-12; find last '1...' before dew.
    search_end = dew_idx if dew_idx is not None else len(section1)
    for i in range(search_end - 1, -1, -1):
        if re.fullmatch(r"1[01]\d{3}", section1[i]):
            temp_idx = i
            break

    if temp_idx is not None:
        result["temperature_c"] = _decode_sn_temperature(section1[temp_idx])
        consumed.add(temp_idx)
    if dew_idx is not None:
        result["dew_point_c"] = _decode_sn_temperature(section1[dew_idx])
        consumed.add(dew_idx)

    # --- Nddff: '[0-8]....' group immediately before temperature. ---
    nddff_idx = None
    if temp_idx is not None and temp_idx - 1 >= 0 and re.fullmatch(r"[0-8]\d{4}", section1[temp_idx - 1]):
        nddff_idx = temp_idx - 1
    else:
        # Fallback: first '[0-8]....' not already a temperature group.
        for i, tok in enumerate(section1):
            if i in consumed:
                continue
            if re.fullmatch(r"[0-8]\d{4}", tok) and not re.fullmatch(r"[12][01]\d{3}", tok):
                nddff_idx = i
                break

    if nddff_idx is not None:
        nddff = section1[nddff_idx]
        n_char = nddff[0]
        result["cloud_oktas"] = None if n_char == "/" else _safe_int(n_char)
        result["cloud_oktas_meaning"] = _cloud_meaning(n_char)
        dd, ff = nddff[1:3], nddff[3:5]
        result["wind_variable"] = dd == "99"
        result["wind_direction_deg"] = (
            None if dd == "99" or _is_missing(dd) or not dd.isdigit() else int(dd) * 10
        )
        result["wind_speed_knots"] = None if _is_missing(ff) or not ff.isdigit() else int(ff)
        consumed.add(nddff_idx)

        # Optional iRixhVV immediately before Nddff.
        vis_idx = nddff_idx - 1
        if vis_idx >= 0 and vis_idx not in consumed and re.fullmatch(r"[0-4/]\d\d\d\d", section1[vis_idx]):
            result["iRixhVV"] = section1[vis_idx]
            consumed.add(vis_idx)

    # --- Remaining section-1 groups (scan by group-id digit). ---
    for i, tok in enumerate(section1):
        if i in consumed or _is_missing(tok):
            continue
        if re.fullmatch(r"3\d{4}", tok):
            result["station_pressure_hpa"] = _decode_pressure_tenths(tok[1:])
        elif re.fullmatch(r"4\d{4}", tok):
            result["sea_level_pressure_hpa"] = _decode_pressure_tenths(tok[1:])
        elif re.fullmatch(r"5\d{4}", tok):
            result["pressure_tendency"] = _safe_int(tok[1])
            result["pressure_change_hpa"] = None if not tok[2:].isdigit() else int(tok[2:]) / 10.0
        elif re.fullmatch(r"6\d{4}", tok):
            result["precipitation_mm"] = _decode_precip(tok)
        elif re.fullmatch(r"7\S{4}", tok):
            result["present_weather_ww"] = _safe_int(tok[1:3])
            result["past_weather_w1"] = _safe_int(tok[3])
            result["past_weather_w2"] = _safe_int(tok[4])
        elif re.fullmatch(r"8.{4}", tok):
            result["cloud_group_8NCCC"] = tok  # cloud layer detail (not fully decoded)
        elif re.fullmatch(r"[12][01]\d{3}", tok):
            pass  # already captured
        else:
            result["section1_extra"].append(tok)

    return result


def _find_pattern(tokens: list[str], pattern: str) -> int | None:
    for i, tok in enumerate(tokens):
        if re.fullmatch(pattern, tok):
            return i
    return None


def _two_digits(text: str) -> int | None:
    return int(text) if text and text.isdigit() and len(text) == 2 else None


def _safe_int(text: str) -> int | None:
    return int(text) if text and text.isdigit() else None


def _cloud_meaning(n: str) -> str:
    table = {
        "0": "0 oktas (clear)", "1": "1 okta", "2": "2 oktas", "3": "3 oktas",
        "4": "4 oktas", "5": "5 oktas", "6": "6 oktas", "7": "7 oktas",
        "8": "8 oktas (overcast)", "9": "sky obscured / not observable", "/": "not observed",
    }
    return table.get(n, "unknown")


def _decode_precip(tok: str) -> float | None:
    rrr = tok[1:4]
    if _is_missing(rrr) or not rrr.isdigit():
        return None
    value = int(rrr)
    if value == 999:
        return None  # trace
    return value / 10.0
