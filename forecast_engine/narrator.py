"""Plain-English meteorological translators and narrative generators.

Everything here is **rule-based and deterministic**: the same numbers
always produce the same sentence.  No text is invented beyond what the
data supports, and every card states the variable it is based on.

Used by the Everyday Weather view (friendly) and shared with the
analytical views (no humour there).
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import pandas as pd

CARDINALS = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number


def _cardinal(degrees: float | None) -> str:
    if degrees is None:
        return "variable"
    return CARDINALS[int((degrees % 360) / 22.5 + 0.5) % 16]


# --------------------------------------------------------------------
# Comfort & moisture
# --------------------------------------------------------------------
def dew_point_comfort(dew_c: float | None, rh: float | None = None) -> dict:
    """Translate dew point into how the air actually feels."""
    if dew_c is None:
        return {"level": "unknown", "emoji": "❔", "label": "Humidity unknown",
                "detail": "Dew point was not returned for this hour."}

    if dew_c < 5:
        level, emoji, label = "dry", "🏜️", "Bone dry"
        detail = "Very little moisture in the air — lips and skin may feel dry."
    elif dew_c < 10:
        level, emoji, label = "crisp", "🍃", "Crisp & dry"
        detail = "Comfortable, dry air. Great for outdoor work and drying laundry."
    elif dew_c < 16:
        level, emoji, label = "comfortable", "😊", "Comfortable"
        detail = "Pleasant moisture level — most people feel comfortable."
    elif dew_c < 19:
        level, emoji, label = "slightly_humid", "💧", "Slightly humid"
        detail = "A little sticky, but still manageable in the shade."
    elif dew_c < 22:
        level, emoji, label = "humid", "😓", "Humid & sticky"
        detail = "Sweat evaporates more slowly. Take breaks and drink water."
    elif dew_c < 24:
        level, emoji, label = "oppressive", "🥵", "Oppressive & muggy"
        detail = "Sweat evaporates slowly — heat stress builds quickly outdoors."
    else:
        level, emoji, label = "brutal", "🌫️", "Tropical sauna"
        detail = "Extreme moisture. Avoid heavy outdoor exertion; watch for heat illness."

    if rh is not None and rh >= 90 and dew_c >= 16:
        detail += " Relative humidity is near saturation, so fog and condensation are likely."
    return {"level": level, "emoji": emoji, "label": label, "detail": detail,
            "dew_point_c": round(dew_c, 1)}


# --------------------------------------------------------------------
# Agricultural risk badges
# --------------------------------------------------------------------
def agri_badges(
    vpd_kpa: float | None,
    rh: float | None = None,
    leaf_wetness_hours: float | None = None,
    soil_moisture: float | None = None,
) -> list[dict]:
    """Actionable disease / spray / irrigation badges from model diagnostics."""
    badges: list[dict] = []

    if vpd_kpa is not None:
        if vpd_kpa < 0.4:
            badges.append({
                "level": "danger", "badge": "High fungal / disease risk",
                "detail": "VPD below 0.4 kPa with humid air — hold off on foliar spraying "
                          "and scout for disease.",
            })
        elif vpd_kpa < 0.8:
            badges.append({
                "level": "warn", "badge": "Slow drying · disease watch",
                "detail": "Low vapour-pressure deficit: leaves dry slowly. Avoid evening irrigation.",
            })
        elif vpd_kpa <= 2.0:
            badges.append({
                "level": "good", "badge": "Spray window open",
                "detail": "VPD is in the moderate range — good conditions for foliar sprays "
                          "and normal transpiration.",
            })
        elif vpd_kpa <= 3.0:
            badges.append({
                "level": "warn", "badge": "High evaporative demand",
                "detail": "VPD above 2 kPa — crops transpire hard. Check irrigation and avoid "
                          "midday spraying.",
            })
        else:
            badges.append({
                "level": "danger", "badge": "Severe moisture stress",
                "detail": "VPD above 3 kPa — stomata may close and young plants can scorch. "
                          "Irrigate early morning or evening.",
            })

    if leaf_wetness_hours is not None and leaf_wetness_hours >= 8:
        badges.append({
            "level": "warn", "badge": f"Leaf wetness {leaf_wetness_hours:.0f} h",
            "detail": "Long leaf-wetness duration favours fungal infection. Inspect susceptible crops.",
        })

    if rh is not None and rh >= 85 and (vpd_kpa is None or vpd_kpa >= 0.4):
        badges.append({
            "level": "warn", "badge": f"RH {rh:.0f}%",
            "detail": "Very humid air. Ventilate greenhouses and avoid overhead watering late in the day.",
        })

    if soil_moisture is not None:
        if soil_moisture < 0.10:
            badges.append({
                "level": "danger", "badge": "Soil water very low",
                "detail": "Modelled 0–7 cm soil moisture is below 0.10 m³/m³ — irrigation is likely needed.",
            })
        elif soil_moisture > 0.40:
            badges.append({
                "level": "warn", "badge": "Soil near saturation",
                "detail": "Modelled surface soil is very wet — avoid traffic and check drainage.",
            })

    return badges


# --------------------------------------------------------------------
# Pressure tendency
# --------------------------------------------------------------------
def pressure_tendency(hourly: pd.DataFrame) -> dict:
    """3-hour pressure change from the hourly frame (model values)."""
    if hourly is None or hourly.empty:
        return {"delta_3h_hpa": None, "label": "unknown", "detail": ""}

    column = "pressure_msl" if "pressure_msl" in hourly.columns else (
        "surface_pressure" if "surface_pressure" in hourly.columns else None
    )
    if column is None:
        return {"delta_3h_hpa": None, "label": "unknown", "detail": ""}

    series = pd.to_numeric(hourly[column], errors="coerce").dropna()
    if len(series) < 4:
        return {"delta_3h_hpa": None, "label": "unknown", "detail": ""}

    delta = float(series.iloc[3] - series.iloc[0])
    if delta <= -1.5:
        label, detail = "falling", "Pressure is falling — unsettled or wetter weather is more likely."
    elif delta >= 1.5:
        label, detail = "rising", "Pressure is rising — conditions are likely to settle."
    else:
        label, detail = "steady", "Pressure is steady — little change expected in the next few hours."
    return {"delta_3h_hpa": round(delta, 1), "label": label, "detail": detail}


# --------------------------------------------------------------------
# "Why is this happening?" weather story
# --------------------------------------------------------------------
def weather_story(
    current: dict,
    hourly: pd.DataFrame | None = None,
    convective: pd.DataFrame | None = None,
) -> str:
    """Two or three sentences grounded in wind, moisture, pressure and CAPE."""
    temp = _num(current.get("temperature_2m"))
    dew = _num(current.get("dew_point_2m"))
    rh = _num(current.get("relative_humidity_2m"))
    wind_speed = _num(current.get("wind_speed_10m"))
    wind_dir = _num(current.get("wind_direction_10m"))

    sentences: list[str] = []

    if wind_dir is not None and wind_speed is not None:
        sentences.append(
            f"A {_cardinal(wind_dir)} flow ({wind_dir:.0f}°) at {wind_speed:.0f} km/h "
            f"is steering the air over this point."
        )
    elif wind_speed is not None:
        sentences.append(f"Winds are around {wind_speed:.0f} km/h.")

    if temp is not None and dew is not None:
        spread = temp - dew
        if spread <= 2:
            moisture = "The air is nearly saturated, so cloud, fog or drizzle is easy to form."
        elif spread <= 6:
            moisture = "There is enough low-level moisture for cumulus cloud to build."
        else:
            moisture = "The air is relatively dry, which suppresses cloud growth near the surface."
        sentences.append(moisture)
    elif rh is not None:
        sentences.append(
            "Relative humidity is high, so the air is close to saturation."
            if rh >= 85
            else "Relative humidity is moderate to low, which limits cloud formation."
        )

    tendency = pressure_tendency(hourly) if hourly is not None else {"label": "unknown", "detail": ""}
    if tendency["label"] != "unknown":
        sentences.append(tendency["detail"])

    cape = None
    if convective is not None and not convective.empty and "cape" in convective:
        cape_series = pd.to_numeric(convective["cape"], errors="coerce").dropna().head(12)
        if not cape_series.empty:
            cape = float(cape_series.max())

    if cape is not None:
        if cape >= 2500:
            sentences.append(
                f"Convective available potential energy peaks near {cape:.0f} J/kg — "
                "strong thunderstorm potential if a trigger arrives."
            )
        elif cape >= 1000:
            sentences.append(
                f"CAPE reaches about {cape:.0f} J/kg, enough for afternoon showers or isolated storms."
            )
        elif cape >= 300:
            sentences.append(
                f"CAPE is modest ({cape:.0f} J/kg), so only shallow convection is likely."
            )

    return " ".join(sentences[:3]) if sentences else (
        "Not enough variables were returned to build a full explanation for this hour."
    )


# --------------------------------------------------------------------
# "This Day in History"
# --------------------------------------------------------------------
def this_day_in_history(
    forecast_high: float | None,
    forecast_low: float | None,
    forecast_rain: float | None,
    normals: dict | None,
    history: list[dict] | None = None,
    target: date | None = None,
) -> dict:
    """Compare today's forecast with the multi-year reanalysis normal."""
    normals = normals or {}
    target = target or date.today()
    label = target.strftime("%d %b")
    lines: list[str] = []

    tmax_mean = _num(normals.get("tmax_mean"))
    tmin_mean = _num(normals.get("tmin_mean"))
    precip_mean = _num(normals.get("precip_mean"))
    years = normals.get("years")

    if forecast_high is not None and tmax_mean is not None:
        diff = forecast_high - tmax_mean
        direction = "warmer" if diff >= 0 else "cooler"
        lines.append(
            f"Today's forecast high of {forecast_high:.1f} °C is "
            f"{abs(diff):.1f} °C {direction} than the {years or 'multi'}-year "
            f"average for {label} ({tmax_mean:.1f} °C)."
        )
    if forecast_low is not None and tmin_mean is not None:
        diff = forecast_low - tmin_mean
        direction = "milder" if diff >= 0 else "cooler"
        lines.append(
            f"The forecast low of {forecast_low:.1f} °C is {abs(diff):.1f} °C "
            f"{direction} than the {years or 'multi'}-year night-time average ({tmin_mean:.1f} °C)."
        )
    if forecast_rain is not None and precip_mean is not None:
        if forecast_rain <= 0.2 and precip_mean >= 1.0:
            lines.append(
                f"Forecast rain ({forecast_rain:.1f} mm) is well below the {precip_mean:.1f} mm "
                f"normal — historically this date is often wetter."
            )
        elif forecast_rain > precip_mean * 2 and forecast_rain >= 5:
            lines.append(
                f"Forecast rain ({forecast_rain:.1f} mm) is more than double the "
                f"{precip_mean:.1f} mm normal for this date."
            )
        else:
            lines.append(
                f"Forecast rain ({forecast_rain:.1f} mm) is close to the {precip_mean:.1f} mm "
                f"normal for {label}."
            )

    percentile = None
    warmest = coolest = wettest = None
    rows = [row for row in (history or []) if row.get("tmax") is not None]
    if rows and forecast_high is not None:
        below = sum(1 for row in rows if row["tmax"] < forecast_high)
        percentile = round(100.0 * below / len(rows), 0)
        warmest = max(rows, key=lambda row: row["tmax"])
        coolest = min(rows, key=lambda row: row["tmax"])
    wet_rows = [row for row in (history or []) if row.get("precip") is not None]
    if wet_rows:
        wettest = max(wet_rows, key=lambda row: row["precip"])

    if percentile is not None:
        if percentile >= 90:
            lines.append(f"That would rank among the warmest ~{100 - percentile:.0f}% of {label} days on record here.")
        elif percentile <= 10:
            lines.append(f"That would rank among the coolest ~{percentile:.0f}% of {label} days on record here.")

    return {
        "lines": lines,
        "percentile": percentile,
        "warmest": warmest,
        "coolest": coolest,
        "wettest": wettest,
        "normals": normals,
        "years": years,
    }


# --------------------------------------------------------------------
# Best windows today
# --------------------------------------------------------------------
def _window_from_scores(
    times: pd.Series, scores: list[float], hours: int = 3
) -> dict | None:
    if not scores or len(scores) < hours:
        return None
    best_start = 0
    best_value = -1e9
    for start in range(0, len(scores) - hours + 1):
        value = sum(scores[start:start + hours]) / hours
        if value > best_value:
            best_value, best_start = value, start
    if best_value <= -1e8:
        return None
    start_time = times.iloc[best_start]
    end_time = times.iloc[min(best_start + hours - 1, len(times) - 1)]
    return {
        "start": start_time,
        "end": end_time,
        "score": round(float(best_value), 1),
        "hours": hours,
    }


def best_windows(
    hourly: pd.DataFrame,
    rain_threshold: float = 0.1,
    window_hours: int = 3,
) -> dict:
    """Best 3-hour windows for outdoor time, drying/errands and travel."""
    if hourly is None or hourly.empty or "time" not in hourly.columns:
        return {"outdoor": None, "drying": None, "travel": None, "status": "unavailable"}

    frame = hourly.head(48).copy().reset_index(drop=True)
    times = pd.to_datetime(frame["time"], errors="coerce")

    def _series(column: str) -> pd.Series:
        if column in frame.columns:
            return pd.to_numeric(frame[column], errors="coerce")
        return pd.Series([float("nan")] * len(frame))

    temp = _series("temperature_2m")
    rh = _series("relative_humidity_2m")
    wind = _series("wind_speed_10m")
    rain = _series("precipitation").fillna(0)
    radiation = _series("shortwave_radiation")
    visibility = _series("visibility")

    rain_penalty = [70.0 if value >= rain_threshold else 0.0 for value in rain]

    def _value(series: pd.Series, index: int, default: float) -> float:
        value = series.iloc[index] if index < len(series) else float("nan")
        return default if pd.isna(value) else float(value)

    outdoor, drying, travel = [], [], []
    for index in range(len(frame)):
        t = _value(temp, index, 24.0)
        h = _value(rh, index, 60.0)
        w = _value(wind, index, 10.0)
        rad = _value(radiation, index, 300.0)
        vis = _value(visibility, index, 10000.0)

        outdoor.append(
            100 - rain_penalty[index] - abs(t - 24.0) * 2.2
            - max(0.0, w - 25.0) * 1.2 - max(0.0, h - 75.0) * 0.5
        )
        drying.append(
            100 - rain_penalty[index] - h * 0.55 + min(rad, 900.0) * 0.05
            + min(w, 25.0) * 0.5
        )
        travel.append(
            100 - rain_penalty[index] - max(0.0, 2000.0 - vis) / 60.0
            - max(0.0, w - 40.0) * 1.5
        )

    return {
        "status": "success",
        "outdoor": _window_from_scores(times, outdoor, window_hours),
        "drying": _window_from_scores(times, drying, window_hours),
        "travel": _window_from_scores(times, travel, window_hours),
        "rain_threshold": rain_threshold,
    }


# --------------------------------------------------------------------
# Plain-English metric hints (learn-as-you-go pills)
# --------------------------------------------------------------------
PLAIN_METRIC_HINTS: dict[str, str] = {
    "temperature": "Air temperature at 2 m above ground.",
    "dew_point": "The temperature at which air becomes saturated. Higher = more moisture.",
    "humidity": "How full of water vapour the air is, as a percentage of its capacity.",
    "vpd": "Vapour-pressure deficit: the 'dryness' of the air. Low = humid, high = thirsty air.",
    "wind": "Average wind speed at 10 m. Gusts can be much stronger.",
    "pressure": "Air pressure. Falling pressure often means unsettled weather.",
    "rain_probability": "Chance of measurable rain at that hour, from the model ensemble.",
    "soil_moisture": "Water content of the top soil layer (m³ of water per m³ of soil).",
    "cape": "Convective available potential energy — fuel for thunderstorms (J/kg).",
    "cin": "Convective inhibition — a 'lid' that suppresses storms (J/kg).",
    "lifted_index": "Stability index. Below 0 suggests unstable, storm-favourable air.",
}


def metric_hint(key: str) -> str:
    return PLAIN_METRIC_HINTS.get(key, "")


def model_agreement_text(agreement: dict | None) -> str:
    """Plain sentence describing multi-model spread."""
    if not agreement or not agreement.get("n_models"):
        return "Multi-model spread is unavailable for this location."
    spread = agreement.get("temperature_spread_mean_c")
    models = agreement.get("n_models")
    if spread is None:
        return f"{models} models were combined, but spread could not be computed."
    if spread < 1.0:
        quality = "tight — the models broadly agree"
    elif spread < 2.5:
        quality = "moderate — expect some uncertainty"
    else:
        quality = "wide — the models disagree, so treat the forecast cautiously"
    return (
        f"{models} models (ECMWF, GFS, ICON) were combined. Average temperature spread "
        f"is {spread:.1f} °C, which is {quality}."
    )


def thunderstorm_window(convective: pd.DataFrame | None, hours: int = 12) -> str | None:
    """Identify the most likely convective hour from CAPE/CIN."""
    if convective is None or convective.empty or "cape" not in convective:
        return None
    frame = convective.head(hours).copy()
    cape = pd.to_numeric(frame.get("cape"), errors="coerce").fillna(0)
    cin = pd.to_numeric(frame.get("convective_inhibition"), errors="coerce").fillna(0)
    score = cape + cin * 0.5  # CIN is negative, so this penalises capped profiles
    if score.empty or score.max() < 500:
        return None
    index = int(score.idxmax())
    when = pd.to_datetime(frame.loc[index, "time"], errors="coerce")
    if pd.isna(when):
        return None
    return when.strftime("%H:%M")
