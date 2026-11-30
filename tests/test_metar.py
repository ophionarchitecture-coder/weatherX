"""METAR (FM-15) encode + decode."""

from datetime import datetime, timezone

import pytest

from weatherx.metar import decode_metar, encode_metar

REAL_METAR = "KJFK 291751Z 21009KT 10SM FEW200 BKN250 11/03 A3003 RMK SLP170 T01060033 10128 20050 58002 $"


def test_decode_real_kjfk_metar():
    d = decode_metar(REAL_METAR)
    assert d["station"] == "KJFK"
    assert d["wind_direction_deg"] == 210
    assert d["wind_direction_cardinal"] == "SSW"
    assert d["wind_speed_kt"] == 9.0
    assert d["visibility_m"] == 16093.44
    assert d["temperature_c"] == 11.0
    assert d["dew_point_c"] == 3.0
    assert d["relative_humidity_pct"] is not None
    assert abs(d["altimeter_hpa"] - 1016.9) < 0.2
    assert d["sea_level_pressure_hpa"] == 1017.0          # SLP170 remarks
    assert d["precise_temperature_c"] == 10.6             # T01060033
    assert d["precise_dew_point_c"] == 3.3
    assert len(d["clouds"]) == 2
    assert d["clouds"][0]["cover"] == "FEW"


def test_encode_decode_round_trip():
    msg = encode_metar(
        station="KJFK", observation_time_utc=datetime(2026, 11, 29, 17, 51, tzinfo=timezone.utc),
        wind_direction_deg=210, wind_speed_kt=9, temperature_c=11, dew_point_c=3,
        visibility_m=16093, clouds=[("FEW", 20000), ("BKN", 25000)], altimeter_hpa=1017.0,
    )
    assert msg.startswith("METAR KJFK 291751Z 21009KT")
    assert "9999" in msg                                  # visibility capped
    d = decode_metar(msg)
    assert d["temperature_c"] == 11 and d["dew_point_c"] == 3
    assert d["wind_speed_kt"] == 9 and d["wind_direction_deg"] == 210
    assert d["visibility_m"] == 9999
    assert d["qnh_hpa"] == 1017


def test_encode_rejects_bad_station():
    with pytest.raises(ValueError):
        encode_metar(station="XX", observation_time_utc="291751Z", wind_direction_deg=0,
                     wind_speed_kt=0, temperature_c=0, dew_point_c=0)
