"""Real-time location: browser geolocation component + IP fallback."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests
import streamlit as st

from .net import polite_get

_GEO_COMPONENT_DIR = Path(__file__).resolve().parent / "geo_component"

_geo_component = st.components.v1.declare_component(
    "weatherx_geolocation",
    path=str(_GEO_COMPONENT_DIR),
)

IP_GEOLOCATION_URL = "http://ip-api.com/json/{ip}"
IP_GEOLOCATION_TIMEOUT = 10


def geolocate(key: str = "geolocate") -> dict | None:
    """Render a 'Use my current location' button (browser geolocation).

    Returns a dict ``{latitude, longitude, accuracy, timestamp, source}``
    once the user grants permission, ``{"error": ...}`` on failure, or
    ``None`` before any click.  Requires HTTPS (or localhost) and a
    browser that supports the Geolocation API.
    """
    return _geo_component(key=key, default=None)


def _is_public_ip(ip: str | None) -> bool:
    if not ip:
        return False
    ip = ip.strip()
    if ip in ("127.0.0.1", "::1", "localhost"):
        return False
    # RFC1918 / link-local / unique-local.
    if ip.startswith(("10.", "192.168.", "169.254.", "fc", "fd", "fe80")):
        return False
    if ip.startswith("172."):
        try:
            second = int(ip.split(".")[1])
            if 16 <= second <= 31:
                return False
        except (ValueError, IndexError):
            pass
    return True


def ip_based_location() -> dict:
    """Best-effort real-time location from the user's public IP.

    Uses `st.context.ip_address` + a free IP-geolocation service.
    Approximate (city-level), and unavailable on localhost.  Honest
    fallback; never fabricated.
    """
    ip = getattr(st.context, "ip_address", None)
    if not _is_public_ip(ip):
        return {"status": "unavailable", "reason": "No public client IP (e.g. running on localhost)."}
    try:
        response = polite_get(IP_GEOLOCATION_URL.format(ip=ip), timeout=IP_GEOLOCATION_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        if data.get("status") != "success" or data.get("lat") is None or data.get("lon") is None:
            return {"status": "unavailable", "reason": data.get("message", "IP geolocation failed.")}
        return {
            "status": "success",
            "latitude": float(data["lat"]),
            "longitude": float(data["lon"]),
            "accuracy": None,  # city-level; exact accuracy unknown
            "city": data.get("city"),
            "country": data.get("country"),
            "source": "ip_geolocation",
        }
    except requests.RequestException as error:
        return {"status": "unavailable", "reason": f"Network error: {error}"}
    except (ValueError, KeyError, TypeError) as error:
        return {"status": "unavailable", "reason": f"IP geolocation error: {error}"}
