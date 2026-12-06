"""Tests for the MetPy-based derived-variable helpers (weatherx.meto_calc)."""

from __future__ import annotations

import math

import pytest

from weatherx import meto_calc as mc


def test_dew_point_matches_reference():
    value = mc.dew_point(30.0, 70.0)
    assert value is not None
    assert value == pytest.approx(23.9, abs=0.5)
    # Dew point can never exceed the air temperature.
    assert value <= 30.0


def test_dew_point_saturated_is_temperature():
    value = mc.dew_point(18.0, 100.0)
    assert value is not None
    assert value == pytest.approx(18.0, abs=0.2)


def test_wet_bulb_between_dew_point_and_temperature():
    dew = mc.dew_point(30.0, 70.0)
    wet = mc.wet_bulb(1000.0, 30.0, dew)
    assert wet is not None
    assert dew - 0.5 <= wet <= 30.5


def test_mixing_ratio_matches_reference():
    value = mc.mixing_ratio(1000.0, 29.6)
    assert value is not None
    assert value == pytest.approx(18.97, abs=0.4)


def test_heat_index_is_sensible_and_above_temperature():
    value = mc.heat_index(30.0, 70.0)
    assert value is not None
    assert value == pytest.approx(35.0, abs=1.5)
    assert 30.0 <= value <= 45.0


def test_heat_index_below_comfort_threshold_returns_temperature():
    value = mc.heat_index(20.0, 50.0)
    assert value == pytest.approx(20.0, abs=1.0)


def test_wind_chill_cold_and_windy():
    value = mc.wind_chill(2.0, 20.0)
    assert value is not None
    assert value == pytest.approx(-2.7, abs=1.5)
    assert value < 2.0


def test_wind_chill_calm_returns_temperature():
    assert mc.wind_chill(25.0, 0.0) == pytest.approx(25.0)


def test_apparent_temperature_present():
    value = mc.apparent_temperature(30.0, 70.0, 5.0)
    assert value is not None
    assert value == pytest.approx(35.0, abs=2.0)


def test_comfort_indices_bundle_and_missing_inputs():
    values = mc.comfort_indices(30.0, 70.0, 5.0, 1000.0)
    for key in (
        "dew_point_c",
        "wet_bulb_c",
        "mixing_ratio_g_per_kg",
        "heat_index_c",
        "apparent_temperature_c",
        "wind_chill_c",
        "virtual_temperature_c",
        "air_density_kg_m3",
    ):
        assert key in values
        assert values[key] is not None

    empty = mc.comfort_indices(None, None, None, None)
    assert all(value is None for value in empty.values())


def test_fallbacks_when_metpy_is_unavailable(monkeypatch):
    monkeypatch.setattr(mc, "_HAVE_MPY", False)
    assert mc.dew_point(30.0, 70.0) == pytest.approx(23.9, abs=0.5)
    assert mc.heat_index(30.0, 70.0) == pytest.approx(35.0, abs=3.0)
    assert mc.wind_chill(2.0, 20.0) == pytest.approx(-2.7, abs=3.0)
    assert mc.mixing_ratio(1000.0, 29.6) == pytest.approx(18.97, abs=0.4)
    wet = mc.wet_bulb(1000.0, 30.0, 23.9)
    assert wet is not None and 23.0 <= wet <= 30.5


def test_implausible_metpy_result_is_rejected(monkeypatch):
    monkeypatch.setattr(mc, "_mp_heat_index", lambda temp, rh: 999.0)
    value = mc.heat_index(30.0, 70.0)
    assert value is not None
    assert math.isfinite(value)
    assert 30.0 <= value <= 45.0


def test_invalid_inputs_return_none():
    assert mc.dew_point(None, 50.0) is None
    assert mc.dew_point(20.0, None) is None
    assert mc.wet_bulb(None, 20.0, 10.0) is None
    assert mc.mixing_ratio(1000.0, None) is None
    assert mc.mixing_ratio(1000.0, 1200.0) is None
    assert mc.wind_chill(None, 10.0) is None
