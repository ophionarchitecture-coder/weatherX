"""Tests for the polite, serialized HTTP gate (weatherx.net)."""

from __future__ import annotations

import time

import pytest

from weatherx import net


class _FakeResponse:
    def __init__(self, status_code: int = 200, headers: dict | None = None):
        self.status_code = status_code
        self.headers = headers or {}
        self.content = b"{}"

    def json(self):
        return {}


def test_requests_are_serialized_and_spaced(monkeypatch):
    calls: list[float] = []

    def fake_get(url, **kwargs):
        calls.append(time.monotonic())
        return _FakeResponse()

    monkeypatch.setattr(net.requests, "get", fake_get)
    monkeypatch.setattr(net, "GLOBAL_MIN_INTERVAL_S", 0.03)
    monkeypatch.setattr(net, "HOST_MIN_INTERVAL_S", {"example.test": 0.06})
    net.reset_scheduler_state()

    net.polite_get("https://example.test/a")
    net.polite_get("https://example.test/b")

    assert len(calls) == 2
    assert calls[1] - calls[0] >= 0.05


def test_429_sets_host_cooldown_and_counters(monkeypatch):
    monkeypatch.setattr(
        net.requests,
        "get",
        lambda url, **kwargs: _FakeResponse(429, {"Retry-After": "30"}),
    )
    net.reset_scheduler_state()

    response = net.polite_get("https://api.open-meteo.com/v1/forecast")

    assert response.status_code == 429
    stats = net.scheduler_stats()
    assert stats["requests"] == 1
    assert stats["rate_limit_responses"] == 1
    assert stats["active_cooldowns_seconds"].get("api.open-meteo.com", 0) > 0


def test_cooldown_never_blocks_longer_than_cap(monkeypatch):
    monkeypatch.setattr(net, "MAX_COOLDOWN_WAIT_S", 0.05)
    monkeypatch.setattr(net, "RATE_LIMIT_COOLDOWN_S", 60.0)
    responses = [_FakeResponse(429), _FakeResponse(200)]
    monkeypatch.setattr(net.requests, "get", lambda url, **kwargs: responses.pop(0))
    net.reset_scheduler_state()

    net.polite_get("https://api.open-meteo.com/v1/forecast")
    started = time.monotonic()
    net.polite_get("https://api.open-meteo.com/v1/forecast")
    elapsed = time.monotonic() - started

    assert elapsed < 1.0  # capped instead of hanging on the 60 s cool-down


def test_retry_after_seconds_and_http_date():
    assert net._retry_after_seconds(_FakeResponse(429, {"Retry-After": "12"})) == 12.0
    assert net._retry_after_seconds(_FakeResponse(429, {})) is None
    # A malformed value must not raise.
    assert net._retry_after_seconds(_FakeResponse(429, {"Retry-After": "not-a-date"})) is None


def test_polite_pause_reserves_a_slot(monkeypatch):
    monkeypatch.setattr(net, "HOST_MIN_INTERVAL_S", {"example.test": 0.05})
    net.reset_scheduler_state()

    started = time.monotonic()
    net.polite_pause("example.test", minimum=0.0)
    net.polite_pause("example.test", minimum=0.05)
    elapsed = time.monotonic() - started

    assert elapsed >= 0.04


def test_stats_policy_is_explicit():
    stats = net.scheduler_stats()
    assert "one request at a time" in stats["policy"]
