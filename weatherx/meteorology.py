"""Meteorological reference data and derived-quantity helpers.

Everything here is *pure*: no Streamlit, no network.  Units are
explicit in the names so students can see exactly what is computed.
Derived quantities are diagnostic aids computed from model inputs;
they are not independent observations.
"""

from __future__ import annotations

import math
from typing import Any

# --------------------------------------------------------------------
# WMO weather-code interpretation (WW in SYNOP; Open-Meteo `weather_code`)
# --------------------------------------------------------------------
WEATHER_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snowfall",
    73: "Moderate snowfall",
    75: "Heavy snowfall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

# Weather-code groups for quick filtering / colouring.
WEATHER_CODE_GROUPS: dict[str, list[int]] = {
    "Clear / cloudy": [0, 1, 2, 3],
    "Fog": [45, 48],
    "Drizzle": [51, 53, 55, 56, 57],
    "Rain": [61, 63, 65, 66, 67],
    "Snow": [71, 73, 75, 77, 85, 86],
    "Rain showers": [80, 81, 82],
    "Thunderstorm": [95, 96, 99],
}


def describe_weather_code(code: Any) -> str:
    """Return a human-readable description for a WMO weather code."""
    if code is None:
        return "Unavailable"
    try:
        return WEATHER_CODES.get(int(code), "Unknown weather condition")
    except (TypeError, ValueError):
        return "Unknown weather condition"


# Reverse map for encoding a known meaning back to its code.
_WEATHER_CODE_REVERSE = {meaning.lower(): code for code, meaning in WEATHER_CODES.items()}


def encode_weather_code(meaning: str) -> int | None:
    """Encode a weather description back to its WMO code (simplified set)."""
    return _WEATHER_CODE_REVERSE.get(meaning.strip().lower())


# --------------------------------------------------------------------
# Numeric safety
# --------------------------------------------------------------------
def safe_float(value: Any) -> float | None:
    """Convert to a finite float, or return None."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


# --------------------------------------------------------------------
# Unit conversions (explicit, student-friendly)
# --------------------------------------------------------------------
def celsius_to_kelvin(temp_c: float) -> float:
    return temp_c + 273.15


def kelvin_to_celsius(temp_k: float) -> float:
    return temp_k - 273.15


def kmh_to_ms(speed_kmh: float) -> float:
    """km/h -> m/s."""
    return speed_kmh / 3.6


def kmh_to_knots(speed_kmh: float) -> float:
    """km/h -> knots (1 knot = 1.852 km/h)."""
    return speed_kmh / 1.852


def ms_to_kmh(speed_ms: float) -> float:
    return speed_ms * 3.6


def ms_to_knots(speed_ms: float) -> float:
    return speed_ms * 1.943844


def knots_to_ms(speed_knots: float) -> float:
    return speed_knots * 0.514444


def hpa_to_kpa(pressure_hpa: float) -> float:
    return pressure_hpa / 10.0


def hpa_to_pa(pressure_hpa: float) -> float:
    return pressure_hpa * 100.0


# --------------------------------------------------------------------
# Wind conventions
# --------------------------------------------------------------------
# Meteorological convention: wind direction is the direction the wind
# blows FROM, measured clockwise from true north, in degrees.
_COMPASS_16 = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]


def cardinal_direction(degrees: Any) -> str:
    """16-point compass label for a wind direction in degrees (FROM)."""
    value = safe_float(degrees)
    if value is None:
        return "Unavailable"
    index = int(round((value % 360.0) / 22.5)) % 16
    return _COMPASS_16[index]


def wind_arrow(degrees: Any) -> str:
    """A small arrow pointing where the wind blows TOWARD (for display).

    Wind direction is conventionally *from*; the arrow shown to users
    points the opposite way to reduce confusion.
    """
    value = safe_float(degrees)
    if value is None:
        return "·"
    arrows = ["↓", "↙", "←", "↖", "↑", "↗", "→", "↘"]
    # FROM direction -> arrow pointing TO (from + 180).
    index = int(round(((value + 180.0) % 360.0) / 45.0)) % 8
    return arrows[index]


# Beaufort scale (WMO), thresholds in m/s.  Source: WMO No. 8.
_BEAUFORT: list[tuple[int, str, str, float]] = [
    # (number, name, description, min_speed_ms)
    (0, "Calm", "Smoke rises vertically; sea like a mirror", 0.0),
    (1, "Light air", "Smoke drifts; sea ripples without crests", 0.3),
    (2, "Light breeze", "Wind felt on face; small wavelets", 1.6),
    (3, "Gentle breeze", "Leaves and small twigs in motion", 3.4),
    (4, "Moderate breeze", "Dust/small branches move; small waves", 5.5),
    (5, "Fresh breeze", "Small trees in leaf sway", 8.0),
    (6, "Strong breeze", "Large branches move; whistling in wires", 10.8),
    (7, "Near gale", "Whole trees in motion; resistance walking", 13.9),
    (8, "Gale", "Twigs break off; progress impeded", 17.2),
    (9, "Strong gale", "Slight structural damage; branches break", 20.8),
    (10, "Storm", "Trees uprooted; structural damage likely", 24.5),
    (11, "Violent storm", "Widespread damage", 28.5),
    (12, "Hurricane force", "Devastation", 32.7),
]


def beaufort_scale(speed_kmh: Any) -> dict[str, Any]:
    """Map a wind speed in km/h onto the WMO Beaufort scale.

    Returns a dict with ``number``, ``name``, ``description`` and the
    converted ``speed_ms`` / ``speed_knots`` for reference.
    """
    value = safe_float(speed_kmh)
    if value is None:
        return {"number": None, "name": "Unavailable", "description": "", "speed_ms": None, "speed_knots": None}

    speed_ms = kmh_to_ms(value)
    number, name, description, _ = _BEAUFORT[0]
    for num, label, desc, min_ms in _BEAUFORT:
        if speed_ms >= min_ms:
            number, name, description = num, label, desc
        else:
            break

    return {
        "number": number,
        "name": name,
        "description": description,
        "speed_ms": speed_ms,
        "speed_knots": kmh_to_knots(value),
    }


# --------------------------------------------------------------------
# Precipitation intensity (hourly accumulation -> class)
# --------------------------------------------------------------------
def rain_intensity_class(mm_per_hour: Any) -> str:
    """Classify hourly rainfall rate (mm/h).  Thresholds per WMO-style use."""
    value = safe_float(mm_per_hour)
    if value is None or value <= 0:
        return "None"
    if value < 2.5:
        return "Light"
    if value < 7.5:
        return "Moderate"
    if value < 50.0:
        return "Heavy"
    return "Violent"


# --------------------------------------------------------------------
# Thermodynamics (from temperature / dew point / humidity / pressure)
# --------------------------------------------------------------------
def saturation_vapor_pressure_hpa(temp_c: float) -> float:
    """Saturation vapour pressure over water (Tetens/Magnus form).

    e_s(T) = 6.112 * exp(17.62 T / (243.12 + T))   [hPa]
    """
    return 6.112 * math.exp((17.62 * temp_c) / (243.12 + temp_c))


def vapor_pressure_from_dew_point_hpa(dew_point_c: float) -> float:
    """Actual vapour pressure e_a from dew point (e_a = e_s(Td))."""
    return saturation_vapor_pressure_hpa(dew_point_c)


def vapor_pressure_from_rh_hpa(temp_c: float, relative_humidity: float) -> float:
    """Actual vapour pressure e_a from RH (%): e_a = e_s(T) * RH / 100."""
    rh = max(0.0, min(100.0, relative_humidity))
    return saturation_vapor_pressure_hpa(temp_c) * rh / 100.0


def relative_humidity_from_dew_point(temp_c: float, dew_point_c: float) -> float:
    """RH (%) recomputed as 100 * e_s(Td) / e_s(T), clamped to [0, 100]."""
    es = saturation_vapor_pressure_hpa(temp_c)
    if es <= 0:
        return 0.0
    rh = 100.0 * saturation_vapor_pressure_hpa(dew_point_c) / es
    return max(0.0, min(100.0, rh))


def vapor_pressure_deficit_hpa(temp_c: float, relative_humidity: float) -> float:
    """Vapour pressure deficit VPD = e_s(T) - e_a  [hPa]."""
    return max(0.0, saturation_vapor_pressure_hpa(temp_c) - vapor_pressure_from_rh_hpa(temp_c, relative_humidity))


def dew_point_deficit_c(temp_c: float, dew_point_c: float) -> float:
    """Dew-point deficit (spread) T - Td  [°C]."""
    return temp_c - dew_point_c


def mixing_ratio_g_per_kg(vapor_pressure_hpa: float, pressure_hpa: float) -> float | None:
    """Mixing ratio w = 622 e / (p - e)  [g kg-1]."""
    if pressure_hpa <= vapor_pressure_hpa or pressure_hpa <= 0:
        return None
    return 622.0 * vapor_pressure_hpa / (pressure_hpa - vapor_pressure_hpa)


def specific_humidity_g_per_kg(vapor_pressure_hpa: float, pressure_hpa: float) -> float | None:
    """Specific humidity q = 622 e / (p - 0.378 e)  [g kg-1]."""
    if pressure_hpa <= 0:
        return None
    return 622.0 * vapor_pressure_hpa / (pressure_hpa - 0.378 * vapor_pressure_hpa)


def virtual_temperature_c(temp_c: float, mixing_ratio_g_per_kg_value: float) -> float:
    """Virtual temperature Tv = T_k (1 + 0.61 w) - 273.15  [°C]."""
    t_k = celsius_to_kelvin(temp_c)
    w = mixing_ratio_g_per_kg_value / 1000.0
    return kelvin_to_celsius(t_k * (1.0 + 0.61 * w))


def air_density_kg_m3(pressure_hpa: float, temp_c: float, mixing_ratio_g_per_kg_value: float = 0.0) -> float | None:
    """Moist-air density rho = p / (R_d T_v)  [kg m-3]; R_d = 287.05.

    Uses station pressure (not sea-level) and virtual temperature.
    """
    if pressure_hpa <= 0:
        return None
    p_pa = hpa_to_pa(pressure_hpa)
    w = mixing_ratio_g_per_kg_value / 1000.0
    t_k = celsius_to_kelvin(temp_c)
    tv_k = t_k * (1.0 + 0.61 * w)
    if tv_k <= 0:
        return None
    return p_pa / (287.05 * tv_k)


def derived_thermodynamics(
    temp_c: float | None,
    dew_point_c: float | None,
    relative_humidity: float | None,
    pressure_hpa: float | None,
) -> dict[str, float | None]:
    """Bundle commonly taught diagnostic quantities for display.

    Chooses vapour pressure from dew point when available, otherwise
    from RH.  Returns Nones for anything not computable.
    """
    out: dict[str, float | None] = {
        "saturation_vapor_pressure_hpa": None,
        "vapor_pressure_hpa": None,
        "vapor_pressure_deficit_hpa": None,
        "dew_point_deficit_c": None,
        "relative_humidity_recomputed": None,
        "mixing_ratio_g_per_kg": None,
        "specific_humidity_g_per_kg": None,
        "virtual_temperature_c": None,
        "air_density_kg_m3": None,
        "temperature_kelvin": None,
    }

    if temp_c is None:
        return out

    es = saturation_vapor_pressure_hpa(temp_c)
    out["saturation_vapor_pressure_hpa"] = es
    out["temperature_kelvin"] = celsius_to_kelvin(temp_c)

    ea: float | None = None
    if dew_point_c is not None:
        ea = vapor_pressure_from_dew_point_hpa(dew_point_c)
        out["dew_point_deficit_c"] = dew_point_deficit_c(temp_c, dew_point_c)
        out["relative_humidity_recomputed"] = relative_humidity_from_dew_point(temp_c, dew_point_c)
    elif relative_humidity is not None:
        ea = vapor_pressure_from_rh_hpa(temp_c, relative_humidity)

    if ea is not None:
        out["vapor_pressure_hpa"] = ea
        if es is not None:
            out["vapor_pressure_deficit_hpa"] = max(0.0, es - ea)
        if pressure_hpa is not None and pressure_hpa > ea:
            w = mixing_ratio_g_per_kg(ea, pressure_hpa)
            out["mixing_ratio_g_per_kg"] = w
            out["specific_humidity_g_per_kg"] = specific_humidity_g_per_kg(ea, pressure_hpa)
            if w is not None:
                out["virtual_temperature_c"] = virtual_temperature_c(temp_c, w)
                out["air_density_kg_m3"] = air_density_kg_m3(pressure_hpa, temp_c, w)

    return out
