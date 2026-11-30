"""Agrometeorology engine: crop scoring, soil handling, timelines."""

from datetime import date

import pandas as pd

from weatherx.agro import (
    CROP_DATABASE,
    agro_indicators,
    aridity_index,
    climate_zone,
    crop_timeline,
    daily_gdd,
    daily_water_balance,
    field_timeline,
    gdd_summary,
    normalise_soil_test,
    rank_crops,
    score_crop,
    soil_auto_profile,
)


def test_climate_zone_boundaries():
    assert climate_zone(7.25) == "tropical"
    assert climate_zone(-7.25) == "tropical"
    assert climate_zone(20) == "subtropical_n"
    assert climate_zone(-20) == "subtropical_s"
    assert climate_zone(45) == "temperate_n"
    assert climate_zone(-45) == "temperate_s"


def test_maize_scores_strong_in_tropical_may():
    result = score_crop(
        CROP_DATABASE["maize"], zone="tropical", month=5,
        temperature_c=25, soil_moisture=0.20, ph=6.5,
    )
    assert result["score"] == 100.0
    assert result["label"] == "Strong match"
    assert any("planting window" in r for r in result["reasons"])


def test_ph_unknown_is_flagged_not_invented():
    result = score_crop(
        CROP_DATABASE["maize"], zone="tropical", month=5,
        temperature_c=25, soil_moisture=0.20, ph=None,
    )
    assert result["score"] < 100
    assert any("pH not tested" in w for w in result["warnings"])


def test_rank_crops_sorted_and_bounded():
    ranked = rank_crops(
        latitude=7.25, month=5, temperature_c=25,
        soil_moisture=0.20, ph=6.5,
    )
    assert len(ranked) == len(CROP_DATABASE)
    scores = [item["score"] for item in ranked]
    assert scores == sorted(scores, reverse=True)
    assert all(0 <= score <= 100 for score in scores)


def test_normalise_soil_test_keeps_supplied_values_and_warns():
    soil = normalise_soil_test(
        ph=6.4, organic_matter_pct=2.1, nitrogen_mg_kg=12,
        phosphorus_mg_kg=9, potassium_mg_kg=110,
        texture="Loam", depth_cm=20,
    )
    assert soil["measured"] is True
    assert soil["ph"] == 6.4
    assert soil["texture"] == "Loam"
    assert soil["warnings"] == []

    bad = normalise_soil_test(ph=99, texture="Moon dust")
    assert bad["ph"] is None
    assert bad["texture"] == "Unknown"
    assert len(bad["warnings"]) >= 2


def test_auto_soil_never_invents_chemistry():
    profile = soil_auto_profile(
        {"soil_moisture_0_to_7cm": 0.18, "soil_temperature_0cm": 24.0},
        hourly=pd.DataFrame(),
        nasa_frame=pd.DataFrame(),
    )
    assert profile["measured"] is False
    assert profile["ph"] is None
    assert profile["nitrogen_mg_kg"] is None
    assert "pH" in profile["missing"]
    assert profile["soil_moisture_0_7"] == 0.18


def test_crop_timeline_covers_full_season():
    stages = crop_timeline(CROP_DATABASE["maize"], date(2026, 5, 1), 120)
    assert len(stages) == 6
    assert stages[0]["start"] == date(2026, 5, 1)
    assert stages[-1]["end"] == date(2026, 8, 29)
    for earlier, later in zip(stages, stages[1:]):
        assert earlier["end"] == later["start"]


def _hourly():
    return pd.DataFrame({
        "time": pd.to_datetime([
            "2026-05-01T00:00", "2026-05-01T12:00",
            "2026-05-02T00:00", "2026-05-02T12:00",
        ]),
        "temperature_2m": [20.0, 30.0, 22.0, 32.0],
        "relative_humidity_2m": [95.0, 60.0, 92.0, 55.0],
        "dew_point_2m": [19.0, 15.0, 21.0, 14.0],
        "precipitation": [2.0, 0.0, 0.0, 0.0],
        "et0_fao_evapotranspiration": [0.1, 3.0, 0.2, 3.5],
        "soil_moisture_0_to_7cm": [0.22, 0.20, 0.21, 0.19],
        "soil_temperature_0cm": [22.0, 28.0, 23.0, 29.0],
    })


def test_daily_water_balance_sums_rain_and_et0():
    balance = daily_water_balance(_hourly())
    assert len(balance) == 2
    assert balance["rain_mm"].iloc[0] == 2.0
    assert round(balance["et0_mm"].iloc[0], 2) == 3.1
    assert round(balance["water_balance_mm"].iloc[0], 2) == -1.1


def test_gdd_from_daily_max_min():
    daily = pd.DataFrame({
        "date": ["2026-05-01", "2026-05-02"],
        "temperature_2m_max": [30.0, 34.0],
        "temperature_2m_min": [20.0, 22.0],
    })
    gdd = daily_gdd(daily, base_c=10.0)
    assert gdd["gdd"].tolist() == [15.0, 18.0]

    summary = gdd_summary(daily, _hourly(), base_c=10.0, maturity_gdd=150.0)
    assert summary["total"] == 33.0
    assert summary["estimated_days_to_maturity"] == 9


def test_field_timeline_has_flags_and_columns():
    timeline = field_timeline(_hourly(), days=14)
    assert len(timeline) == 2
    assert "water_balance_mm" in timeline.columns
    assert "field_flag" in timeline.columns
    assert timeline["field_flag"].notna().all()


def test_agro_indicators_and_aridity():
    indicators = agro_indicators(
        {"soil_moisture_0_to_7cm": 0.2, "soil_temperature_0cm": 24.0},
        _hourly(), daily_frame=None, daily_rain=None,
    )
    assert indicators["rain_7d_mm"] == 2.0
    assert indicators["et0_7d_mm"] is not None
    assert indicators["heat_stress_hours"] >= 0
    assert indicators["leaf_wetness_hours"] >= 1
    assert aridity_index(50.0, 100.0) == 0.5
    assert aridity_index(50.0, 0.0) is None
