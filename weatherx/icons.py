"""Weather-condition icons (emoji) keyed to WMO weather codes + scenes."""

from __future__ import annotations

from typing import Any

from .meteorology import safe_float

# WMO code -> emoji icon (like real weather apps).
WEATHER_ICONS: dict[int, str] = {
    0: "☀️",            # clear sky
    1: "🌤️",            # mainly clear
    2: "⛅",            # partly cloudy
    3: "☁️",            # overcast
    45: "🌫️",           # fog
    48: "🌫️",           # depositing rime fog
    51: "🌦️",           # light drizzle
    53: "🌦️",           # moderate drizzle
    55: "🌧️",           # dense drizzle
    56: "🌧️",           # light freezing drizzle
    57: "🌧️",           # dense freezing drizzle
    61: "🌧️",           # slight rain
    63: "🌧️",           # moderate rain
    65: "🌧️",           # heavy rain
    66: "🌧️",           # light freezing rain
    67: "🌧️",           # heavy freezing rain
    71: "❄️",           # slight snow
    73: "❄️",           # moderate snow
    75: "❄️",           # heavy snow
    77: "🌨️",           # snow grains
    80: "🌦️",           # slight rain showers
    81: "🌧️",           # moderate rain showers
    82: "⛈️",           # violent rain showers
    85: "🌨️",           # slight snow showers
    86: "🌨️",           # heavy snow showers
    95: "⛈️",           # thunderstorm
    96: "⛈️",           # thunderstorm slight hail
    99: "⛈️",           # thunderstorm heavy hail
}

SCENE_ICONS: dict[str, str] = {
    "clear": "☀️",
    "cloudy": "☁️",
    "rain": "🌧️",
    "storm": "⛈️",
    "snow": "❄️",
    "fog": "🌫️",
    "unknown": "🌡️",
}


def weather_icon(code: Any) -> str:
    """Emoji icon for a WMO weather code; safe for None/garbage."""
    value = safe_float(code)
    if value is None:
        return "🌡️"
    return WEATHER_ICONS.get(int(value), "🌡️")


def scene_icon(scene: str | None) -> str:
    return SCENE_ICONS.get(scene or "unknown", "🌡️")


def compass_arrow(degrees: Any) -> str:
    arrows = ["↑", "↗", "→", "↘", "↓", "↙", "←", "↖"]
    value = safe_float(degrees)
    if value is None:
        return "·"
    # wind FROM; arrow points where it blows TO
    return arrows[int(round(((value + 180.0) % 360.0) / 45.0)) % 8]
