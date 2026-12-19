"""Real-time location: in-page browser geolocation + IP fallback.

The GPS button is a Streamlit **components v2** component, so its JavaScript
runs in the app page itself (no sandboxed iframe). This matters on hosted
deployments (e.g. Render/HTTPS): iframe-based components can have the
Geolocation API blocked by browser permissions policies even though the same
button works on localhost. An older v1/iframe component is kept as a fallback
for Streamlit installs that do not provide components v2.

No network access happens at import time.  Coordinates are validated before use.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests
import streamlit as st

from .net import polite_get

IP_GEOLOCATION_URL = "http://ip-api.com/json/{ip}"
IP_GEOLOCATION_TIMEOUT = 10

# ---------------------------------------------------------------------------
# In-page (v2) geolocation component.  Runs in the top-level page: no iframe
# feature-policy / sandbox restrictions, so browser GPS works on HTTPS hosts.
# ---------------------------------------------------------------------------
_GEO_HTML = """
<button data-geo-locate type="button">📍 Use my current location</button>
<div class="geo-status"></div>
"""

_GEO_CSS = """
button[data-geo-locate] {
  width: 100%; padding: 8px 10px; border-radius: 8px; cursor: pointer;
  background: #1f6feb; color: #fff; border: 1px solid #388bfd; font-size: 14px;
}
button[data-geo-locate]:hover { background: #388bfd; }
button[data-geo-locate]:disabled { opacity: 0.5; cursor: default; }
.geo-status { margin-top: 6px; font-size: 12px; color: #9caec2; min-height: 1em; }
"""

_GEO_JS = """
export default function(component) {
  const { setTriggerValue, parentElement } = component;
  const button = parentElement.querySelector("button[data-geo-locate]");
  const status = parentElement.querySelector(".geo-status");
  if (!button || !status) return;

  button.onclick = function () {
    if (!navigator.geolocation) {
      status.textContent = "Geolocation is not supported by this browser.";
      setTriggerValue("geo_error", {
        request_id: Date.now(), message: "Geolocation not supported"
      });
      return;
    }
    button.disabled = true;
    status.textContent = "Requesting location permission…";
    navigator.geolocation.getCurrentPosition(
      function (pos) {
        const c = pos.coords || {};
        status.textContent = "Location acquired (±" + Math.round(c.accuracy || 0) + " m).";
        button.disabled = false;
        setTriggerValue("geo_location", {
          request_id: Date.now(),
          latitude: c.latitude,
          longitude: c.longitude,
          accuracy: c.accuracy,
          timestamp: pos.timestamp,
          source: "browser_geolocation"
        });
      },
      function (err) {
        const message = (err && err.message) || ("code " + (err && err.code));
        status.textContent = "Could not get location: " + message;
        button.disabled = false;
        setTriggerValue("geo_error", {
          request_id: Date.now(), message: message, code: err ? err.code : null
        });
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
    );
  };
}
"""


def _noop() -> None:
    """Callback placeholder; the trigger value is read from the result."""


_geo_component: Any = None
try:  # components v2 requires Streamlit >= 1.67
    from streamlit.components.v2 import component as _v2_component

    _geo_component = _v2_component(
        "weatherx_geolocation",
        html=_GEO_HTML,
        css=_GEO_CSS,
        js=_GEO_JS,
    )
except Exception:  # pragma: no cover - older Streamlit installs
    _geo_component = None

# Legacy iframe-based fallback (same original component, unchanged).
_legacy_geo_component: Any = None
if _geo_component is None:
    try:
        _legacy_geo_component = st.components.v1.declare_component(
            "weatherx_geolocation",
            path=str(Path(__file__).resolve().parent / "geo_component"),
        )
    except Exception:  # pragma: no cover
        _legacy_geo_component = None


def geolocate(key: str = "geolocate") -> dict | None:
    """Render a 'Use my current location' button (browser geolocation).

    Returns ``{latitude, longitude, accuracy, timestamp, source}`` once the
    user grants permission, ``{"error": ...}`` on failure, or ``None`` before
    any click.  Requires HTTPS (or localhost) and a browser that supports the
    Geolocation API.
    """
    if _geo_component is not None:
        result = _geo_component(
            key=key,
            on_geo_location_change=_noop,
            on_geo_error_change=_noop,
        )
        location = getattr(result, "geo_location", None)
        error = getattr(result, "geo_error", None)

        # Trigger values persist across reruns. A request_id makes each click
        # unique so a click is handled once, and "clear real-time location"
        # does not immediately restore a stale position.
        if isinstance(location, dict) and location.get("latitude") is not None:
            request_id = location.get("request_id")
            last = f"_geo_last_location_{key}"
            if request_id is not None and st.session_state.get(last) != request_id:
                st.session_state[last] = request_id
                return {
                    "latitude": float(location["latitude"]),
                    "longitude": float(location["longitude"]),
                    "accuracy": location.get("accuracy"),
                    "timestamp": location.get("timestamp"),
                    "source": location.get("source", "browser_geolocation"),
                }

        if isinstance(error, dict) and error.get("message"):
            request_id = error.get("request_id")
            last = f"_geo_last_error_{key}"
            if request_id is not None and st.session_state.get(last) != request_id:
                st.session_state[last] = request_id
                return {"error": str(error["message"]), "code": error.get("code")}

        return None

    if _legacy_geo_component is not None:
        return _legacy_geo_component(key=key, default=None)
    return None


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
