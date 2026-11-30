"""Pick a weather scene for a conditional background image.

"If it will rain, show the raining pic, and so on."  Scene keys match
optional image files named ``weather_<scene>.{svg,png,jpg,jpeg,webp,gif}``
(or ``background_<scene>.*``); otherwise fall back to ``background.*``.

This uses the **provider's current + forecast** data; nothing is invented.
"""

from __future__ import annotations

from typing import Any

from .meteorology import safe_float

# WMO weather codes grouped into scenes.
_CLEAR = {0, 1}
_CLOUDY = {2, 3}
_FOG = {45, 48}
_DRIZZLE = {51, 53, 55, 56, 57}
_RAIN = {61, 63, 65, 66, 67, 80, 81, 82}
_SNOW = {71, 73, 75, 77, 85, 86}
_STORM = {95, 96, 99}

RAIN_SCENES = _DRIZZLE | _RAIN
SNOW_SCENES = _SNOW

# Canonical scene keys.
SCENE_CLEAR = "clear"
SCENE_CLOUDY = "cloudy"
SCENE_RAIN = "rain"
SCENE_STORM = "storm"
SCENE_SNOW = "snow"
SCENE_FOG = "fog"
SCENE_UNKNOWN = "unknown"


def _code(current: dict) -> int | None:
    value = safe_float(current.get("weather_code"))
    return None if value is None else int(value)


def scene_for_weather(
    current: dict,
    rain_analysis: dict | None = None,
    hourly: Any = None,
) -> str:
    """Return a scene key for background selection from real model data.

    Priority: storm > snow > fog > **rain now or in forecast** > cloudy >
    clear.  "If it will rain" considers current precipitation, rainfall
    analysis totals, max probability, and any upcoming hourly precipitation.
    """
    code = _code(current)
    rain_analysis = rain_analysis or {}
    precip_now = safe_float(current.get("precipitation")) or 0.0

    # ---- storm (highest priority) ----
    if code in _STORM:
        return SCENE_STORM

    # ---- snow ----
    if code in _SNOW:
        return SCENE_SNOW

    # ---- fog ----
    if code in _FOG:
        return SCENE_FOG

    # ---- rain: now or **will rain** ----
    rain_total = safe_float(rain_analysis.get("total_mm")) or 0.0
    rain_prob = safe_float(rain_analysis.get("maximum_probability")) or 0.0
    if (
        (code in RAIN_SCENES)
        or precip_now > 0
        or rain_total > 0.1
        or rain_prob >= 50
        or _forecast_rain_soon(hourly)
    ):
        return SCENE_RAIN

    # ---- cloudy ----
    cloud_cover = safe_float(current.get("cloud_cover"))
    if code in _CLOUDY or (cloud_cover is not None and cloud_cover >= 55):
        return SCENE_CLOUDY

    # ---- clear ----
    if code in _CLEAR or (cloud_cover is not None and cloud_cover < 25):
        return SCENE_CLEAR

    return SCENE_UNKNOWN


def _forecast_rain_soon(hourly: Any) -> bool:
    """True if any upcoming hourly timestep has meaningful precipitation."""
    try:
        if hourly is None or len(hourly) == 0:
            return False
        # only look at the next ~24h
        window = hourly.head(24)
        if "precipitation" in window.columns:
            if (window["precipitation"].fillna(0) >= 0.1).any():
                return True
        if "precipitation_probability" in window.columns:
            if (window["precipitation_probability"].fillna(0) >= 60).any():
                return True
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    return False


def scene_label(scene: str) -> str:
    return {
        SCENE_CLEAR: "Clear",
        SCENE_CLOUDY: "Cloudy",
        SCENE_RAIN: "Rain",
        SCENE_STORM: "Storm",
        SCENE_SNOW: "Snow",
        SCENE_FOG: "Fog",
        SCENE_UNKNOWN: "Unknown",
    }.get(scene, scene)
