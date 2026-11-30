"""Provider validation / normalisation (no network)."""

import pandas as pd
import pytest

from weatherx.provider import daily_to_frame, validate_coordinates, validate_hourly_data

N = 4


def _hourly(**overrides):
    base = {
        "time": [f"2026-11-29T0{i}:00" for i in range(N)],
        "temperature_2m": [20, 21, 22, 23],
        "relative_humidity_2m": [80, 79, 78, 77],
        "dew_point_2m": [15, 15, 16, 16],
        "precipitation": [0, 0.5, 1.0, 0],
        "precipitation_probability": [0, 40, 60, 10],
        "rain": [0, 0.5, 1.0, 0],
        "wind_speed_10m": [5, 6, 7, 8],
        "wind_direction_10m": [180, 190, 200, 210],
        "weather_code": [0, 61, 63, 0],
        "soil_moisture_0_to_7cm": [0.2, 0.2, 0.21, 0.21],
        "soil_temperature_0cm": [19, 19, 20, 20],
        "showers": [0, 0, 0, 0],
        "wind_gusts_10m": [10, 11, 12, 13],
    }
    base.update(overrides)
    return base


def test_required_fields_and_no_dropped_columns():
    df = validate_hourly_data({"hourly": _hourly()})
    for col in ("soil_temperature_0cm", "soil_moisture_0_to_7cm", "showers",
                "wind_gusts_10m", "dew_point_2m", "weather_code"):
        assert col in df.columns, col
    assert list(df.index) == list(range(N))            # fresh RangeIndex


def test_missing_required_field_becomes_nan():
    h = _hourly()
    h.pop("soil_moisture_0_to_7cm")
    df = validate_hourly_data({"hourly": h})
    assert "soil_moisture_0_to_7cm" in df.columns
    assert bool(df["soil_moisture_0_to_7cm"].isna().all())


def test_missing_optional_field_becomes_nan():
    h = _hourly()
    h.pop("soil_temperature_0cm")                       # the original crash
    df = validate_hourly_data({"hourly": h})
    assert "soil_temperature_0cm" in df.columns
    assert bool(df["soil_temperature_0cm"].isna().all())


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        validate_hourly_data({"hourly": _hourly(temperature_2m=[1, 2])})


def test_no_hourly_raises():
    with pytest.raises(ValueError):
        validate_hourly_data({"hourly": {"time": []}})
    with pytest.raises(ValueError):
        validate_hourly_data({})


def test_validate_coordinates():
    validate_coordinates(0, 0)
    validate_coordinates(90, 180)
    with pytest.raises(ValueError):
        validate_coordinates(91, 0)
    with pytest.raises(ValueError):
        validate_coordinates(0, 181)


def test_daily_to_frame_pads_and_types():
    frame = daily_to_frame({
        "time": ["2026-11-29", "2026-11-30"],
        "temperature_2m_max": [30, 31], "temperature_2m_min": [20, 21],
        "precipitation_sum": [5, None], "precipitation_probability_max": [50, 60],
        "wind_speed_10m_max": [12, 14], "sunrise": ["06:30", "06:30"], "sunset": ["18:00", "18:00"],
    })
    assert "temperature_2m_max" in frame.columns
    assert len(frame) == 2
    # missing value handled (NaN), never crashes
    assert frame["precipitation_sum"].isna().any()
