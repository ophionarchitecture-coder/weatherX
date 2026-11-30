"""Partial SYNOP (FM-12) encode + decode."""

from datetime import datetime, timezone

import pytest

from weatherx.synop import (
    decode_synop,
    encode_synop_core,
    encode_temperature_group,
    synop_breakdown,
    validate_station_id,
)

OBS = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)

REAL_SYNOP = (
    "AAXX 29004 03772 07142 82903 10110 20103 30134 40165 52010 "
    "60011 761// 88/// 333 55/// 20071 55300 20000 60015 88/03 91007 90710 91107="
)


def _encode(**overrides):
    kwargs = dict(
        station_id="65578", observation_time=OBS, wind_indicator=4,
        cloud_oktas=3, wind_direction=180, wind_speed_knots=5.0,
        temperature_c=25.0, dew_point_c=20.0,
    )
    kwargs.update(overrides)
    return encode_synop_core(**kwargs)


def test_station_id_must_be_five_digits():
    assert validate_station_id(" 65578 ") == "65578"
    with pytest.raises(ValueError):
        validate_station_id("6557")
    with pytest.raises(ValueError):
        validate_station_id("abcde")


def test_temperature_group_encoding():
    assert encode_temperature_group(23.4, 1) == "10234"
    assert encode_temperature_group(-5.0, 1) == "11050"
    assert encode_temperature_group(2.25, 1) == "10023"   # round half up
    assert encode_temperature_group(20.0, 2) == "20200"
    with pytest.raises(ValueError):
        encode_temperature_group(100.0, 1)


def test_encode_structure_and_validation():
    seq = _encode()
    assert seq == "AAXX 29124 65578 31805 10250 20200"
    with pytest.raises(ValueError):
        _encode(observation_time=datetime(2026, 11, 29, 12, 0))   # naive time
    with pytest.raises(ValueError):
        _encode(wind_indicator=5)
    with pytest.raises(ValueError):
        _encode(cloud_oktas=9)
    with pytest.raises(ValueError):
        _encode(wind_direction=361)
    with pytest.raises(ValueError):
        _encode(wind_speed_knots=-1)
    with pytest.raises(ValueError):
        _encode(dew_point_c=30.0, temperature_c=25.0)             # Td > T


def test_breakdown_and_decode_round_trip():
    seq = _encode()
    assert len(synop_breakdown(seq)) == 6
    d = decode_synop(seq)
    assert d["report_type"] == "AAXX"
    assert d["station_id"] == "65578"
    assert d["day"] == 29 and d["hour_utc"] == 12
    assert d["wind_indicator"] == "4"
    assert d["cloud_oktas"] == 3
    assert d["wind_direction_deg"] == 180
    assert d["wind_speed_knots"] == 5
    assert d["temperature_c"] == 25.0
    assert d["dew_point_c"] == 20.0


def test_decode_real_wmo_synop():
    d = decode_synop(REAL_SYNOP)
    assert d["station_id"] == "03772"
    assert d["temperature_c"] == 11.0
    assert d["dew_point_c"] == 10.3
    assert d["station_pressure_hpa"] == 1013.4
    assert d["sea_level_pressure_hpa"] == 1016.5
    assert d["iRixhVV"] == "07142"
    assert d["cloud_oktas"] == 8
    assert d["wind_speed_knots"] == 3
    assert d["present_weather_ww"] == 61
    assert "333" in d["sections"]
