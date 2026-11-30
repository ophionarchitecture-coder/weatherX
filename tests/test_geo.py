"""Geolocation helpers (no network for these checks)."""

from weatherx.geo import _is_public_ip


def test_public_ip_detection():
    assert _is_public_ip("8.8.8.8") is True
    assert _is_public_ip("203.0.113.5") is True
    # localhost / private / link-local are not usable for IP geolocation
    assert _is_public_ip("127.0.0.1") is False
    assert _is_public_ip("::1") is False
    assert _is_public_ip("localhost") is False
    assert _is_public_ip("10.0.0.5") is False
    assert _is_public_ip("192.168.1.10") is False
    assert _is_public_ip("172.16.0.1") is False
    assert _is_public_ip("172.31.255.255") is False
    assert _is_public_ip("169.254.1.1") is False
    assert _is_public_ip(None) is False
    assert _is_public_ip("") is False
