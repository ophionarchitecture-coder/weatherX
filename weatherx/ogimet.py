"""Real SYNOP observations from OGIMET (global WMO stations, no key).

OGIMET relays real coded surface synoptic reports from real stations
worldwide.  These are **station observations**, unlike Open-Meteo model
estimates.  https://www.ogimet.com
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import requests

from .net import polite_get

OGIMET_SYNOP_URL = "https://www.ogimet.com/cgi-bin/getsynop"
REQUEST_TIMEOUT_SECONDS = 25
_SYNOP_HOURS = {"00", "06", "12", "18"}


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y%m%d%H%M")


def _wmo_id(station_id: str) -> str:
    station_id = station_id.strip()
    if not station_id.isdigit() or len(station_id) != 5:
        raise ValueError("WMO station id must contain exactly five digits.")
    return station_id


def fetch_real_synop_ogimet(
    wmo_station_id: str,
    hours_back: int = 12,
    only_synoptic_hours: bool = True,
) -> dict:
    """Fetch the latest real SYNOP for a 5-digit WMO station from OGIMET."""
    try:
        block = _wmo_id(wmo_station_id)
    except ValueError as error:
        return {"status": "unavailable", "reason": str(error)}

    end = datetime.now(timezone.utc)
    begin = end - timedelta(hours=hours_back)
    try:
        response = polite_get(
            OGIMET_SYNOP_URL,
            params={"block": block, "begin": _fmt(begin), "end": _fmt(end)},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        text = response.text.strip()
    except requests.RequestException as error:
        return {"status": "unavailable", "reason": f"Network error: {error}"}

    if not text:
        return {"status": "unavailable", "reason": "No SYNOP returned for this station/time."}

    # OGIMET CSV: block,Y,M,D,H,M,message   (message may contain '==' end marker)
    candidates: list[tuple[str, str]] = []  # (timestamp, message)
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(",", 6)
        if len(parts) < 7:
            continue
        message = parts[6].strip().rstrip("=").strip()
        if not message.startswith(("AAXX", "BBXX")):
            continue
        try:
            stamp = f"{int(parts[1]):04d}{int(parts[2]):02d}{int(parts[3]):02d}{int(parts[4]):02d}{int(parts[5]):02d}"
        except ValueError:
            stamp = ""
        hour = message.split()[1][2:4] if len(message.split()) > 1 else ""
        if only_synoptic_hours and hour not in _SYNOP_HOURS:
            # keep full synoptic reports only; still allow if nothing else
            pass
        candidates.append((stamp, message))

    if not candidates:
        return {"status": "unavailable", "reason": "No usable SYNOP messages found."}

    # Prefer full synoptic-hour reports, then latest.
    synoptic = [c for c in candidates if (len(c[1].split()) > 1 and c[1].split()[1][2:4] in _SYNOP_HOURS)]
    chosen = max(synoptic or candidates, key=lambda c: c[0])

    return {
        "status": "success",
        "source": "OGIMET (real WMO station SYNOP)",
        "data_type": "station_observation",
        "station_id": block,
        "message": chosen[1],
    }
