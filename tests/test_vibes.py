"""Umbrella verdict + truthful sarcasm."""

from weatherx.vibes import sarcastic_remark, umbrella_advice, will_rain


def test_bring_umbrella_when_raining():
    u = umbrella_advice({"weather_code": 61, "precipitation": 1.0}, {"total_mm": 5, "maximum_probability": 80}, None)
    assert u["bring_umbrella"] is True
    assert "umbrella" in u["title"].lower()


def test_umbrella_when_will_rain_forecast():
    assert will_rain({"weather_code": 0}, {"total_mm": 3.0, "maximum_probability": 10}, None) is True
    assert will_rain({"weather_code": 0, "cloud_cover": 5}, {"total_mm": 0, "maximum_probability": 0}, None) is False


def test_no_umbrella_when_clear():
    u = umbrella_advice({"weather_code": 0, "cloud_cover": 5}, {"total_mm": 0, "maximum_probability": 0}, None)
    assert u["bring_umbrella"] is False


def test_sarcasm_is_truthful():
    rain = sarcastic_remark("rain", {"weather_code": 63}, {"total_mm": 12, "maximum_probability": 90}, None)
    assert "rain" in rain.lower() or "umbrella" in rain.lower()
    clear = sarcastic_remark("clear", {"weather_code": 0, "temperature_2m": 32}, {}, None)
    assert "hot" in clear.lower() or "clear" in clear.lower()
    # clear scene must not claim rain
    assert "rain" not in clear.lower()


def test_sarcasm_rain_says_umbrella_when_raining():
    msg = sarcastic_remark("rain", {"weather_code": 63}, {"total_mm": 5, "maximum_probability": 70}, None)
    assert "umbrella" in msg.lower()
