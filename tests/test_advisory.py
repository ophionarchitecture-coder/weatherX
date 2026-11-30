"""Agricultural advisory engine."""

from weatherx.advisory import generate_farmer_advisory


def test_heat_advisory():
    out = generate_farmer_advisory({"temperature_2m": 36}, {"status": "unavailable"})
    assert any("temperature" in a.lower() or "heat" in a.lower() for a in out)


def test_humidity_wind_rainfall_rules():
    current = {"temperature_2m": 20, "relative_humidity_2m": 90, "wind_speed_10m": 40, "precipitation": 1}
    rainfall = {"status": "success", "total_mm": 60.0}
    out = generate_farmer_advisory(current, rainfall)
    text = " ".join(out).lower()
    assert "humidity" in text or "disease" in text
    assert "wind" in text or "lodging" in text
    assert "drainage" in text or "rainfall" in text or "waterlogging" in text


def test_fallback_when_nothing_triggered():
    out = generate_farmer_advisory({"temperature_2m": 20, "relative_humidity_2m": 60}, {"status": "success", "total_mm": 10})
    assert len(out) == 1
    assert "No major threshold-based advisory" in out[0]


def test_little_rainfall_rule():
    out = generate_farmer_advisory({}, {"status": "success", "total_mm": 1.0})
    assert any("little rainfall" in a.lower() for a in out)
