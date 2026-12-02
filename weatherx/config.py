"""Static configuration: app identity, provider endpoint, location data."""

from __future__ import annotations

APP_NAME = "OPHION METEO"
APP_VERSION = "2.0.0"
APP_TAGLINE = (
    "Weather intelligence, decoded for humans and professionals."
)
APP_FOOTER = (
    "Meteorological intelligence and agricultural decision-support "
    "prototype. Forecast estimates are not guaranteed observations. "
    "Always verify critical decisions using authoritative local "
    "meteorological information."
)

# Data provider (free, no API key required).
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
PROVIDER_NAME = "Open-Meteo"
REQUEST_TIMEOUT_SECONDS = 20
# Cache weather + hybrid forecasts for 15 minutes to ride out provider rate limits (429).
CACHE_TTL_SECONDS = 900  # 15 minutes

# Forecast controls.
DEFAULT_FORECAST_DAYS = 7
MIN_FORECAST_DAYS = 1
MAX_FORECAST_DAYS = 16
DEFAULT_RAIN_THRESHOLD_MM = 0.1

# Location database.  Curated presets + EVERY African location with an
# airport (real OpenFlights data, ICAO/IATA, lat/lon). Custom coordinates
# + real-time location also supported.
PRESET_LOCATIONS: dict[str, dict] = {
    "Akure, Nigeria": {"latitude": 7.2571, "longitude": 5.2058, "country": "Nigeria"},
    "Ondo, Nigeria": {"latitude": 7.0932, "longitude": 4.8353, "country": "Nigeria"},
    "Lagos, Nigeria": {"latitude": 6.5244, "longitude": 3.3792, "country": "Nigeria"},
    "Abuja, Nigeria": {"latitude": 9.0765, "longitude": 7.3986, "country": "Nigeria"},
    "Ibadan, Nigeria": {"latitude": 7.3775, "longitude": 3.9470, "country": "Nigeria"},
    "Port Harcourt, Nigeria": {"latitude": 4.8156, "longitude": 7.0498, "country": "Nigeria"},
    "London, United Kingdom": {"latitude": 51.5072, "longitude": -0.1276, "country": "United Kingdom"},
    "New York, USA": {"latitude": 40.7128, "longitude": -74.0060, "country": "United States"},
    "Tokyo, Japan": {"latitude": 35.6762, "longitude": 139.6503, "country": "Japan"},
}


def _load_africa_airports() -> dict[str, dict]:
    """Load real African airport locations (OpenFlights) bundled as JSON."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parent / "data" / "africa_airports.json"
    out: dict[str, dict] = {}
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    for rec in records:
        key = rec.get("display") or rec.get("name")
        if not key:
            continue
        out[key] = {
            "latitude": rec["latitude"],
            "longitude": rec["longitude"],
            "country": rec.get("country", "Africa"),
            "city": rec.get("city"),
            "name": rec.get("name"),
            "iata": rec.get("iata"),
            "icao": rec.get("icao"),
            "airport": True,
        }
    return out


AFRICA_AIRPORTS: dict[str, dict] = _load_africa_airports()

# Everything offered in the location selector.
LOCATIONS: dict[str, dict] = {**PRESET_LOCATIONS, **AFRICA_AIRPORTS}
