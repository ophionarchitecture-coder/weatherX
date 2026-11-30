"""OPHION METEO — reusable weather-intelligence logic.

This package separates *pure* meteorological / data logic from the
Streamlit presentation layer (:mod:`weatherx.ui`).  Nothing in this
package requires a running Streamlit session, which makes it easy to
test, reuse, and read — useful for meteorology students studying how
model data is fetched, validated, and re-derived.
"""

from __future__ import annotations

from .config import APP_NAME, APP_VERSION, LOCATIONS, OPEN_METEO_URL
from .meteorology import describe_weather_code

__all__ = [
    "APP_NAME",
    "APP_VERSION",
    "LOCATIONS",
    "OPEN_METEO_URL",
    "describe_weather_code",
]

__version__ = APP_VERSION
