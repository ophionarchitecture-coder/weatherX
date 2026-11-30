"""Auto-generate METAR/SYNOP for a location (no network; synthetic + ask paths)."""

from datetime import datetime, timezone

from weatherx.generate import generate_metar_for_location, generate_synop_for_location
from weatherx.nasa_power import nasa_power_daily_frame
from weatherx.ogimet import _wmo_id

MODEL = {
    "temperature_2m": 25.0, "dew_point_2m": 18.0, "relative_humidity_2m": 60,
    "wind_speed_10m": 10.0, "wind_direction_10m": 180, "wind_gusts_10m": 15.0,
    "cloud_cover": 50, "surface_pressure": 1005.0, "pressure_msl": 1010.0,
}
OBS = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


# ---- METAR ----
def test_metar_synthetic_draft_when_station_but_no_real_station_data():
    # station given; real live fetch would fail offline -> falls to synthetic draft
    r = generate_metar_for_location(7.25, 5.2, station="DNAA", model_current=MODEL)
    assert r["format"] == "METAR"
    assert r["mode"] in ("synthetic_draft", "real_station")  # offline -> synthetic
    if r["mode"] == "synthetic_draft":
        assert r["real_data"] is False
        assert r["data_type"] == "model_estimate"
        assert r["code"].startswith("METAR DNAA")


def test_metar_needs_input_when_no_station_and_no_obs():
    r = generate_metar_for_location(7.25, 5.2)  # nothing
    assert r["mode"] == "needs_input"
    assert r["missing"]
    assert r["ask"]
    assert r["real_data"] is False


def test_metar_encode_provided_real_obs():
    obs = {"temperature_c": 25, "dew_point_c": 20, "wind_direction_deg": 180, "wind_speed_kt": 5, "visibility_m": 9999}
    r = generate_metar_for_location(0, 0, station="KJFK", obs=obs, obs_time_utc="291751Z")
    # would attempt real live first only when obs is None; obs given -> encode
    assert r["mode"] in ("encoded_real_obs", "real_station")
    if r["mode"] == "encoded_real_obs":
        assert r["real_data"] is True
        assert r["code"].startswith("METAR KJFK")


# ---- SYNOP ----
def test_synop_synthetic_draft_when_wmo_but_no_real_station():
    r = generate_synop_for_location(51.5, -0.12, wmo_station_id="03772", model_current=MODEL, obs_time_utc=OBS)
    assert r["format"] == "SYNOP"
    assert r["mode"] in ("synthetic_draft", "real_station")
    if r["mode"] == "synthetic_draft":
        assert r["real_data"] is False
        assert r["code"].startswith("AAXX")


def test_synop_needs_input_when_no_wmo_and_no_obs():
    r = generate_synop_for_location(7.25, 5.2)
    assert r["mode"] == "needs_input"
    assert any("WMO" in m for m in r["missing"])
    assert r["ask"]


def test_synop_encode_provided_real_obs():
    obs = {"temperature_c": 25, "dew_point_c": 20, "wind_direction_deg": 180, "wind_speed_kt": 5, "cloud_oktas": 3}
    r = generate_synop_for_location(0, 0, wmo_station_id="65578", obs=obs, obs_time_utc=OBS)
    assert r["mode"] in ("encoded_real_obs", "real_station")
    if r["mode"] == "encoded_real_obs":
        assert r["real_data"] is True
        assert r["code"].startswith("AAXX")


# ---- helpers ----
def test_wmo_id_validation():
    assert _wmo_id(" 03772 ") == "03772"
    try:
        _wmo_id("123")
        assert False
    except ValueError:
        pass


def test_nasa_power_daily_frame_pads_and_cleans():
    result = {
        "status": "success",
        "data": {
            "T2M": {"20260101": 25.0, "20260102": -999.0},
            "PRECTOTCORR": {"20260101": 0.0, "20260102": 1.2},
        },
    }
    frame = nasa_power_daily_frame(result)
    assert list(frame.columns) == ["date", "T2M", "PRECTOTCORR"]
    assert len(frame) == 2
    assert frame.loc[1, "T2M"] is None or frame["T2M"].isna().iloc[1]
