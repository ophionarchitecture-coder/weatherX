"""NASA POWER agroclimatology API (free, no key, global).

NASA POWER provides satellite/reanalysis-derived climatology — **not**
local station observations — useful to corroborate/complement Open-Meteo
for farming/meteorology study.  `community="AG"` = agricultural.
https://power.larc.nasa.gov
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import requests

from .net import polite_get

NASA_POWER_URL = "https://power.larc.nasa.gov/api/temporal/{temporal}/point"
REQUEST_TIMEOUT_SECONDS = 40

# Farming/meteorology-relevant daily parameters.
AG_DAILY_PARAMETERS = [
    "T2M",            # mean temperature at 2 m (C)
    "T2M_MAX",        # max temperature at 2 m (C)
    "T2M_MIN",        # min temperature at 2 m (C)
    "PRECTOTCORR",    # corrected precipitation (mm/day)
    "RH2M",           # mean relative humidity at 2 m (%)
    "WS10M",          # mean wind speed at 10 m (m/s)
    "WS10M_MAX",      # max wind speed at 10 m (m/s)
    "ALLSKY_SFC_SW_DWN",  # all-sky surface shortwave downward irradiance (kWh/m2/day)
    "T2MDEW",         # dew point at 2 m (C)
    "GWETROOT",       # root-zone soil wetness (fraction)
    "GWETTOP",        # surface soil wetness (fraction)
]


def fetch_nasa_power(
    latitude: float,
    longitude: float,
    parameters: list[str] | None = None,
    days_back: int = 7,
    community: str = "AG",
    temporal: str = "daily",
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """Fetch NASA POWER data. Returns status success/unavailable; never raises."""
    params_list = parameters or AG_DAILY_PARAMETERS
    today = datetime.now(timezone.utc)
    start = start or (today - timedelta(days=days_back)).strftime("%Y%m%d")
    end = end or today.strftime("%Y%m%d")

    request_params = {
        "parameters": ",".join(params_list),
        "community": community,
        "longitude": longitude,
        "latitude": latitude,
        "start": start,
        "end": end,
        "format": "JSON",
    }
    if temporal == "daily":
        request_params["temporal"] = "daily"  # no-op safety; path already daily

    try:
        response = polite_get(
            NASA_POWER_URL.format(temporal=temporal),
            params={k: v for k, v in request_params.items() if k != "temporal"},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
        parameter = (payload.get("properties") or {}).get("parameter", {})
        header = payload.get("header", {})
        geometry = (payload.get("geometry") or {}).get("coordinates")
        return {
            "status": "success",
            "source": "NASA POWER",
            "data_type": "satellite_reanalysis_estimate",
            "community": community,
            "parameters": params_list,
            "units": (payload.get("parameters") or {}),
            "start": start,
            "end": end,
            "grid_coordinates": geometry,
            "fill_value": header.get("fill_value", -999.0),
            "data": parameter,
        }
    except requests.RequestException as error:
        return {"status": "unavailable", "reason": f"Network error: {error}"}
    except (ValueError, KeyError, TypeError) as error:
        return {"status": "unavailable", "reason": f"NASA POWER data could not be processed: {error}"}


def _num(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if v <= -999.0 or v != v else v  # drop fill value / NaN


def nasa_power_daily_frame(result: dict):
    """Convert a NASA POWER daily result into a tidy pandas DataFrame."""
    import pandas as pd

    if result.get("status") != "success":
        return pd.DataFrame()
    data = result.get("data", {})
    dates = sorted({d for series in data.values() for d in series.keys()})
    rows = []
    for date in dates:
        row = {"date": date}
        for name, series in data.items():
            row[name] = _num(series.get(date))
        rows.append(row)
    return pd.DataFrame(rows)
