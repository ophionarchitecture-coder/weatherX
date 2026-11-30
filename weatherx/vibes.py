"""Umbrella advice + light, **truthful** sarcastic remarks.

Humour never changes the facts. Rain/umbrella advice is driven by real
model/observation data; sarcasm only adds tone. Nothing is fabricated.
"""

from __future__ import annotations

from .meteorology import safe_float

# --------------------------------------------------------------------
# Umbrella
# --------------------------------------------------------------------
def will_rain(current: dict, rain_analysis: dict | None = None, hourly=None) -> bool:
    """True if raining now or likely in the near-term (model data)."""
    rain_analysis = rain_analysis or {}
    code = safe_float(current.get("weather_code"))
    precip_now = safe_float(current.get("precipitation")) or 0.0
    total = safe_float(rain_analysis.get("total_mm")) or 0.0
    prob = safe_float(rain_analysis.get("maximum_probability")) or 0.0

    RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
    if code is not None and int(code) in RAIN_CODES:
        return True
    if precip_now > 0 or total > 0.1 or prob >= 50:
        return True
    # upcoming hourly rain
    try:
        if hourly is not None and len(hourly) > 0:
            w = hourly.head(12)
            if "precipitation" in w.columns and (w["precipitation"].fillna(0) >= 0.1).any():
                return True
            if "precipitation_probability" in w.columns and (w["precipitation_probability"].fillna(0) >= 60).any():
                return True
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    return False


def umbrella_advice(current: dict, rain_analysis: dict | None = None, hourly=None) -> dict:
    """'Bring an umbrella' verdict (honest, data-driven)."""
    raining = will_rain(current, rain_analysis, hourly)
    prob = safe_float((rain_analysis or {}).get("maximum_probability")) or 0.0
    if raining:
        return {
            "bring_umbrella": True,
            "title": "☔ Bring an umbrella",
            "detail": "Rain is expected now or soon. Yes, bring the umbrella you keep pretending you don't have.",
            "probability": prob,
        }
    return {
        "bring_umbrella": False,
        "title": "🌂 You can leave the umbrella home",
        "detail": "No meaningful rain signal in the current + short-term data. Future weather isn't perfectly known.",
        "probability": prob,
    }


# --------------------------------------------------------------------
# Sarcasm (truthful tone only)
# --------------------------------------------------------------------
def sarcastic_remark(scene: str, current: dict, rain_analysis: dict | None = None, hourly=None) -> str:
    """A cheeky but **truthful** remark keyed to the actual scene."""
    rain_analysis = rain_analysis or {}
    prob = safe_float(rain_analysis.get("maximum_probability")) or 0.0
    total = safe_float(rain_analysis.get("total_mm")) or 0.0
    temp = safe_float(current.get("temperature_2m"))

    if scene == "storm":
        return "⛈️ Oh joy, a thunderstorm. Bring an umbrella *and* a sense of adventure. Or stay inside. Your call."
    if scene == "rain" or will_rain(current, rain_analysis, hourly):
        if prob >= 80 or total > 10:
            return "☔ It's going to rain. A lot. Bring the umbrella. Bring the raincoat. Maybe bring a boat."
        return "☔ Rain is in the forecast. Bring an umbrella — you already own one. It's been in the closet since 2019."
    if scene == "snow":
        return "❄️ Snow. Build a snowman. Wear a coat. Bring an umbrella anyway, because why trust your luck."
    if scene == "fog":
        return "🌫️ Fog. Great visibility! (Kidding. It's terrible. Drive slowly.)"
    if scene == "cloudy":
        return "☁️ Cloudy. The sun is shy. Or it left. Hard to say. Dress in layers."
    if scene == "clear":
        base = "☀️ Clear skies. Enjoy it — weather can't stay this nice forever."
        if temp is not None and temp >= 30:
            return "☀️ It's hot. Clear skies. Your hair has chosen violence. Stay hydrated."
        if temp is not None and temp <= 5:
            return "☀️ Clear... and cold. A brutal combination. Layer up."
        return base + " (For once, no umbrella required.)"
    return "🌡️ Conditions are whatever the model says. Verify locally. Bring an umbrella if in doubt."
