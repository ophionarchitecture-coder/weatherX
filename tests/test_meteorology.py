"""Thermodynamics, unit conversions, wind, weather-code, Beaufort."""

import math

from weatherx.meteorology import (
    air_density_kg_m3,
    beaufort_scale,
    cardinal_direction,
    celsius_to_kelvin,
    derived_thermodynamics,
    describe_weather_code,
    encode_weather_code,
    kmh_to_knots,
    kmh_to_ms,
    mixing_ratio_g_per_kg,
    relative_humidity_from_dew_point,
    saturation_vapor_pressure_hpa,
    specific_humidity_g_per_kg,
    vapor_pressure_deficit_hpa,
    virtual_temperature_c,
)


def test_saturation_vapor_pressure_reference():
    # e_s(20 C) ~ 23.4 hPa
    es = saturation_vapor_pressure_hpa(20.0)
    assert 23.0 < es < 23.8


def test_relative_humidity_saturation_is_100():
    assert math.isclose(relative_humidity_from_dew_point(20, 20), 100.0, abs_tol=1e-6)


def test_vpd_zero_when_saturated():
    assert vapor_pressure_deficit_hpa(20, 100.0) < 1e-6


def test_specific_humidity_less_than_mixing_ratio():
    ea = saturation_vapor_pressure_hpa(10)
    w = mixing_ratio_g_per_kg(ea, 1000.0)
    q = specific_humidity_g_per_kg(ea, 1000.0)
    assert w is not None and q is not None
    assert q < w


def test_virtual_temperature_exceeds_temp_when_moist():
    assert virtual_temperature_c(20, 8.0) > 20.0


def test_air_density_physical_range():
    rho = air_density_kg_m3(1000.0, 20.0, 7.5)
    assert rho is not None
    assert 1.1 < rho < 1.25


def test_derived_thermodynamics_bundle():
    d = derived_thermodynamics(25.0, 18.0, 60.0, 1005.0)
    assert d["temperature_kelvin"] == 25.0 + 273.15
    assert d["vapor_pressure_deficit_hpa"] is not None
    assert d["air_density_kg_m3"] is not None
    # no data -> all None
    empty = derived_thermodynamics(None, None, None, None)
    assert empty["temperature_kelvin"] is None


def test_unit_conversions():
    assert kmh_to_knots(1.852) == 1.0
    assert math.isclose(kmh_to_ms(3.6), 1.0)
    assert celsius_to_kelvin(0) == 273.15


def test_cardinal_direction():
    assert cardinal_direction(0) == "N"
    assert cardinal_direction(90) == "E"
    assert cardinal_direction(180) == "S"
    assert cardinal_direction(360) == "N"
    assert cardinal_direction(None) == "Unavailable"


def test_beaufort_scale():
    assert beaufort_scale(0)["number"] == 0
    assert beaufort_scale(25)["number"] == 4       # ~6.9 m/s
    assert beaufort_scale(120)["number"] == 12     # hurricane force
    assert beaufort_scale(None)["number"] is None


def test_weather_code_round_trip():
    assert describe_weather_code(61) == "Slight rain"
    assert describe_weather_code(95) == "Thunderstorm"
    assert describe_weather_code(None) == "Unavailable"
    assert describe_weather_code("x") == "Unknown weather condition"
    assert encode_weather_code("Slight rain") == 61
    assert encode_weather_code("thunderstorm") == 95
    assert encode_weather_code("nope") is None
