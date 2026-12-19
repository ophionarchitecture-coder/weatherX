"""Polite, serialized HTTP access for every upstream weather source.

Why this exists
---------------
The dashboard talks to several free public APIs (Open-Meteo forecast/archive,
aviationweather.gov, NASA POWER, OGIMET).  Even though a single page render
issues its calls sequentially, Streamlit reruns and multiple browser sessions
can overlap, and every cold start fires *all* layers in one burst.  Free
endpoints answer that burst with HTTP 429.

This module provides a single process-wide gate:

* only **one** outbound request is in flight at any moment (across threads),
* consecutive requests are spaced by a small per-host interval,
* a 429 puts that host into a shared cool-down so later callers wait instead of
  piling on,
* :func:`polite_pause` lets clients that use their own HTTP stack (avwx/httpx)
  reserve a spaced slot too.

Nothing here is weather-specific; callers keep their own retry/fallback logic.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

import requests

# Minimum gap between any two requests, and per-host overrides (seconds).
GLOBAL_MIN_INTERVAL_S = 0.6
HOST_MIN_INTERVAL_S: dict[str, float] = {
    "api.open-meteo.com": 1.0,
    "archive-api.open-meteo.com": 1.5,
    "historical-forecast-api.open-meteo.com": 1.2,
    "aviationweather.gov": 1.0,
    "power.larc.nasa.gov": 1.0,
    "www.ogimet.com": 1.5,
    "api.ipify.org": 0.5,
}

# Default cool-down after a 429 when the server sends no Retry-After.
RATE_LIMIT_COOLDOWN_S = 20.0
# Never block a UI request for longer than this; fall through and let callers
# report the failure instead of hanging the page.
MAX_COOLDOWN_WAIT_S = 8.0
DEFAULT_TIMEOUT_S = 20.0

_GATE = threading.Lock()
_last_request_at: dict[str, float] = {}
_cooldown_until: dict[str, float] = {}
_last_global_at = 0.0
_stats = {
    "requests": 0,
    "rate_limits": 0,
    "skipped_requests": 0,
    "waited_seconds": 0.0,
}


def host_of(url: str) -> str:
    """Lower-cased host name for interval/cooldown bookkeeping."""
    return (urlparse(url).netloc or "").lower()


def _retry_after_seconds(response: Any) -> float | None:
    """Parse a Retry-After header (seconds or HTTP-date), if present."""
    headers = getattr(response, "headers", None) or {}
    raw = headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        pass
    try:
        when = parsedate_to_datetime(str(raw))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _spacing_wait(host: str, now: float) -> float:
    """Time to wait for the normal per-host / global spacing."""
    interval = HOST_MIN_INTERVAL_S.get(host, GLOBAL_MIN_INTERVAL_S)
    return max(
        0.0,
        _last_request_at.get(host, 0.0) + interval - now,
        _last_global_at + GLOBAL_MIN_INTERVAL_S - now,
    )


def _cooldown_wait(host: str, now: float) -> float:
    """Remaining 429 cool-down (kept for diagnostics/tests)."""
    return max(0.0, _cooldown_until.get(host, 0.0) - now)


def _cooling_response(url: str) -> requests.Response:
    """A synthetic 429 used while a host is cooling down (no network call)."""
    response = requests.Response()
    response.status_code = 429
    response.url = url
    response.reason = "Too Many Requests (local cool-down)"
    response._content = b""
    response.headers = {}  # type: ignore[assignment]
    return response


def polite_get(
    url: str,
    *,
    params: Any = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    **kwargs: Any,
) -> requests.Response:
    """``requests.get`` through the process-wide single-request gate."""
    global _last_global_at

    host = host_of(url)
    with _GATE:
        now = time.monotonic()
        # If this host asked us to back off, answer immediately instead of
        # blocking the page.  Optional layers then degrade fast and the caller
        # can fall back to another source.
        if _cooldown_until.get(host, 0.0) > now:
            _stats["skipped_requests"] += 1
            return _cooling_response(url)

        wait = _spacing_wait(host, now)
        if wait > 0:
            time.sleep(wait)
            _stats["waited_seconds"] += wait
        try:
            response = requests.get(url, params=params, timeout=timeout, **kwargs)
        finally:
            stamp = time.monotonic()
            _last_request_at[host] = stamp
            _last_global_at = stamp
            _stats["requests"] += 1

        if getattr(response, "status_code", None) == 429:
            cooldown = _retry_after_seconds(response) or RATE_LIMIT_COOLDOWN_S
            cooldown = min(max(cooldown, 5.0), 120.0)
            _cooldown_until[host] = time.monotonic() + cooldown
            _stats["rate_limits"] += 1
        return response


def polite_pause(host: str, minimum: float | None = None) -> None:
    """Reserve a spaced slot before a client that bypasses :func:`polite_get`.

    avwx uses its own ``httpx`` client, so it cannot be routed through
    ``requests``.  Calling this before each avwx network step keeps it in the
    same polite sequence as everything else.
    """
    interval = (
        HOST_MIN_INTERVAL_S.get(host, GLOBAL_MIN_INTERVAL_S)
        if minimum is None
        else minimum
    )
    with _GATE:
        wait = max(
            0.0,
            _last_request_at.get(host, 0.0) + interval - time.monotonic(),
        )
        wait = min(wait, max(MAX_COOLDOWN_WAIT_S, interval))
        if wait > 0:
            time.sleep(wait)
            _stats["waited_seconds"] += wait
        _last_request_at[host] = time.monotonic()


def scheduler_stats() -> dict[str, Any]:
    """Snapshot of gate activity for the debug panel (never raises)."""
    with _GATE:
        cooldowns = {
            host: round(max(0.0, until - time.monotonic()), 1)
            for host, until in _cooldown_until.items()
            if until > time.monotonic()
        }
        return {
            "requests": _stats["requests"],
            "rate_limit_responses": _stats["rate_limits"],
            "skipped_during_cooldown": _stats["skipped_requests"],
            "waited_seconds": round(_stats["waited_seconds"], 1),
            "active_cooldowns_seconds": cooldowns,
            "policy": "one request at a time, spaced per host, 429 fail-fast cool-down",
        }


def reset_scheduler_state() -> None:
    """Clear counters/timestamps (tests and manual troubleshooting)."""
    global _last_global_at
    with _GATE:
        _last_request_at.clear()
        _cooldown_until.clear()
        _last_global_at = 0.0
        _stats["requests"] = 0
        _stats["rate_limits"] = 0
        _stats["skipped_requests"] = 0
        _stats["waited_seconds"] = 0.0
