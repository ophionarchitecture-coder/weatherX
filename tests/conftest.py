"""Shared pytest fixtures."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def fast_request_gate(monkeypatch):
    """Make the polite HTTP gate instant during tests (no real sleeps).

    Tests that specifically exercise spacing override these values again.
    """
    from weatherx import net

    monkeypatch.setattr(net, "GLOBAL_MIN_INTERVAL_S", 0.0)
    monkeypatch.setattr(net, "HOST_MIN_INTERVAL_S", {})
    monkeypatch.setattr(net, "MAX_COOLDOWN_WAIT_S", 0.0)
    net.reset_scheduler_state()
    yield
    net.reset_scheduler_state()
