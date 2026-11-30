"""Agricultural advisory engine (threshold-based, general indicators).

These are *not* crop-specific prescriptions.  Thresholds are simple,
transparent rules over model data; always verify on the ground.
"""

from __future__ import annotations

from .meteorology import safe_float

# Transparent thresholds.
TEMP_HEAT_C = 35.0
TEMP_COOL_C = 10.0
HUMIDITY_HIGH_PCT = 85.0
HUMIDITY_LOW_PCT = 35.0
WIND_STRONG_KMH = 30.0
RAIN_TOTAL_SUBSTANTIAL_MM = 50.0
RAIN_TOTAL_LITTLE_MM = 2.0


def generate_farmer_advisory(current: dict, rainfall: dict) -> list[str]:
    """Return a list of human-readable, threshold-based advisories."""
    advisories: list[str] = []

    humidity = safe_float(current.get("relative_humidity_2m"))
    temperature = safe_float(current.get("temperature_2m"))
    wind = safe_float(current.get("wind_speed_10m"))
    precipitation = safe_float(current.get("precipitation"))

    if temperature is not None:
        if temperature >= TEMP_HEAT_C:
            advisories.append(
                "High air temperature is forecast or estimated. "
                "Monitor heat stress and crop water demand."
            )
        elif temperature <= TEMP_COOL_C:
            advisories.append(
                "Cool conditions are indicated. "
                "Check crop-specific temperature sensitivity."
            )

    if humidity is not None:
        if humidity >= HUMIDITY_HIGH_PCT:
            advisories.append(
                "High atmospheric relative humidity may favour "
                "some crop diseases when suitable leaf-wetness "
                "conditions are also present."
            )
        elif humidity <= HUMIDITY_LOW_PCT:
            advisories.append(
                "Low atmospheric relative humidity may increase "
                "evaporative demand. Assess soil moisture before "
                "making irrigation decisions."
            )

    if wind is not None and wind >= WIND_STRONG_KMH:
        advisories.append(
            "Elevated wind speeds are indicated. "
            "Consider crop lodging and spraying conditions."
        )

    if rainfall.get("status") == "success":
        total = rainfall.get("total_mm")
        if total is not None:
            if total >= RAIN_TOTAL_SUBSTANTIAL_MM:
                advisories.append(
                    "Substantial rainfall accumulation is forecast "
                    "over the selected forecast period. Check "
                    "field drainage and waterlogging risk."
                )
            elif total <= RAIN_TOTAL_LITTLE_MM:
                advisories.append(
                    "Little rainfall accumulation is forecast "
                    "over the selected period. Check actual "
                    "soil moisture and crop water requirements."
                )

    if precipitation is not None and precipitation > 0:
        advisories.append(
            "Precipitation is indicated in the current model "
            "estimate. Verify local field conditions."
        )

    if not advisories:
        advisories.append(
            "No major threshold-based advisory was triggered. "
            "Continue monitoring local conditions."
        )

    return advisories
