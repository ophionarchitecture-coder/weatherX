"""Agrometeorology: crop suitability, field water balance, soil handling.

Everything here is **transparent and rule-based**.  It is deliberately
honest about what is known and what is not:

* Crop planting windows and temperature/water thresholds are **generic,
  indicative agronomic reference values** — not local prescriptions.
  Always confirm with your national extension service.
* "Automatic" soil mode uses only data that actually exists (modelled
  soil moisture/temperature, forecast rainfall, NASA POWER wetness).
  It **never invents** pH, nitrogen, phosphorus, potassium, organic
  matter or texture.  If the farmer has a lab test, that overrides the
  model values.
* Water balance uses the provider's FAO-56 reference evapotranspiration
  (ET₀) when available; otherwise it reports the gap instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable

import pandas as pd

from .meteorology import safe_float

# --------------------------------------------------------------------
# Climate zones (simple latitude bands, not a full Köppen classification)
# --------------------------------------------------------------------
ZONES = ("tropical", "subtropical_n", "subtropical_s", "temperate_n", "temperate_s")

ZONE_LABELS = {
    "tropical": "Tropical (|lat| < 15°)",
    "subtropical_n": "Subtropical north (15–30°N)",
    "subtropical_s": "Subtropical south (15–30°S)",
    "temperate_n": "Temperate north (≥ 30°N)",
    "temperate_s": "Temperate south (≥ 30°S)",
}

MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


def climate_zone(latitude: float | None) -> str:
    """Return the broad climate zone used for indicative planting windows."""
    if latitude is None:
        return "tropical"
    lat = float(latitude)
    if abs(lat) < 15:
        return "tropical"
    if lat >= 30:
        return "temperate_n"
    if lat <= -30:
        return "temperate_s"
    return "subtropical_n" if lat > 0 else "subtropical_s"


def month_list(months: Iterable[int]) -> str:
    """Human-readable month list, e.g. ``March–June``."""
    months = sorted(set(int(m) for m in months if 1 <= int(m) <= 12))
    if not months:
        return "—"
    if len(months) == 1:
        return MONTH_NAMES[months[0] - 1]
    if months == list(range(months[0], months[-1] + 1)):
        return f"{MONTH_NAMES[months[0] - 1]}–{MONTH_NAMES[months[-1] - 1]}"
    return ", ".join(MONTH_NAMES[m - 1] for m in months)


# --------------------------------------------------------------------
# Crop database (indicative reference values)
# --------------------------------------------------------------------
@dataclass(frozen=True)
class Crop:
    key: str
    name: str
    emoji: str
    zones: dict[str, tuple[int, ...]]
    t_min: float
    t_opt_min: float
    t_opt_max: float
    t_max: float
    water_min_mm: float
    water_max_mm: float
    days_min: int
    days_max: int
    ph_min: float
    ph_max: float
    gdd_base_c: float
    gdd_maturity: float
    drought: str
    note: str

    @property
    def days_mid(self) -> int:
        return int(round((self.days_min + self.days_max) / 2))

    @property
    def water_mid_mm(self) -> float:
        return (self.water_min_mm + self.water_max_mm) / 2


def _crop(
    key: str,
    name: str,
    emoji: str,
    *,
    tropical: tuple[int, ...] = (),
    subtropical_n: tuple[int, ...] = (),
    subtropical_s: tuple[int, ...] = (),
    temperate_n: tuple[int, ...] = (),
    temperate_s: tuple[int, ...] = (),
    **kwargs: Any,
) -> Crop:
    zones = {
        "tropical": tropical,
        "subtropical_n": subtropical_n,
        "subtropical_s": subtropical_s,
        "temperate_n": temperate_n,
        "temperate_s": temperate_s,
    }
    return Crop(key=key, name=name, emoji=emoji, zones=zones, **kwargs)


CROP_DATABASE: dict[str, Crop] = {
    c.key: c
    for c in [
        _crop("maize", "Maize (corn)", "🌽",
              tropical=(3, 4, 5, 6, 7, 8, 9), subtropical_n=(3, 4, 5, 6, 7),
              subtropical_s=(10, 11, 12, 1), temperate_n=(4, 5, 6), temperate_s=(10, 11, 12),
              t_min=10, t_opt_min=20, t_opt_max=32, t_max=40,
              water_min_mm=400, water_max_mm=700, days_min=90, days_max=140,
              ph_min=5.5, ph_max=7.5, gdd_base_c=10, gdd_maturity=1700,
              drought="moderate", note="Staple cereal; sensitive to waterlogging at flowering."),
        _crop("rice", "Rice (paddy)", "🌾",
              tropical=(4, 5, 6, 7, 8, 9, 10), subtropical_n=(5, 6, 7),
              subtropical_s=(11, 12, 1), temperate_n=(5, 6), temperate_s=(10, 11, 12),
              t_min=12, t_opt_min=22, t_opt_max=32, t_max=38,
              water_min_mm=900, water_max_mm=1500, days_min=100, days_max=150,
              ph_min=5.0, ph_max=7.0, gdd_base_c=10, gdd_maturity=2000,
              drought="low", note="Needs reliable water; paddy systems tolerate standing water."),
        _crop("sorghum", "Sorghum", "🌾",
              tropical=(5, 6, 7), subtropical_n=(5, 6, 7), subtropical_s=(11, 12, 1),
              temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=12, t_opt_min=24, t_opt_max=35, t_max=42,
              water_min_mm=300, water_max_mm=500, days_min=90, days_max=130,
              ph_min=5.5, ph_max=8.0, gdd_base_c=10, gdd_maturity=1500,
              drought="high", note="Heat- and drought-tolerant cereal for semi-arid areas."),
        _crop("millet", "Millet (pearl)", "🌾",
              tropical=(6, 7), subtropical_n=(6, 7), subtropical_s=(11, 12, 1),
              temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=12, t_opt_min=24, t_opt_max=35, t_max=42,
              water_min_mm=250, water_max_mm=400, days_min=75, days_max=110,
              ph_min=5.5, ph_max=7.5, gdd_base_c=10, gdd_maturity=1200,
              drought="high", note="Short-season, drought-tolerant; good for marginal soils."),
        _crop("cassava", "Cassava", "🥔",
              tropical=(3, 4, 5, 6, 7, 8, 9, 10), subtropical_n=(4, 5, 6),
              subtropical_s=(10, 11, 12),
              t_min=15, t_opt_min=25, t_opt_max=32, t_max=40,
              water_min_mm=600, water_max_mm=1200, days_min=240, days_max=360,
              ph_min=5.0, ph_max=7.0, gdd_base_c=15, gdd_maturity=2500,
              drought="high", note="Root crop; established once, harvested over months."),
        _crop("cowpea", "Cowpea", "🫘",
              tropical=(6, 7, 8), subtropical_n=(5, 6, 7), subtropical_s=(11, 12, 1),
              temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=12, t_opt_min=22, t_opt_max=32, t_max=38,
              water_min_mm=300, water_max_mm=500, days_min=60, days_max=90,
              ph_min=5.5, ph_max=7.5, gdd_base_c=10, gdd_maturity=1000,
              drought="high", note="Nitrogen-fixing legume; short season, good rotation crop."),
        _crop("groundnut", "Groundnut (peanut)", "🥜",
              tropical=(4, 5, 6), subtropical_n=(4, 5, 6), subtropical_s=(10, 11, 12),
              temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=12, t_opt_min=22, t_opt_max=30, t_max=38,
              water_min_mm=400, water_max_mm=600, days_min=90, days_max=130,
              ph_min=5.5, ph_max=7.0, gdd_base_c=10, gdd_maturity=1400,
              drought="moderate", note="Needs calcium at pegging; avoid waterlogging."),
        _crop("soybean", "Soybean", "🫘",
              tropical=(5, 6, 7), subtropical_n=(5, 6, 7), subtropical_s=(11, 12, 1),
              temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=10, t_opt_min=20, t_opt_max=30, t_max=38,
              water_min_mm=400, water_max_mm=650, days_min=90, days_max=130,
              ph_min=5.5, ph_max=7.0, gdd_base_c=10, gdd_maturity=1600,
              drought="moderate", note="Legume; inoculate seed if the field has no history of soybean."),
        _crop("sesame", "Sesame", "🌿",
              tropical=(5, 6, 7), subtropical_n=(5, 6, 7), subtropical_s=(11, 12, 1),
              temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=15, t_opt_min=25, t_opt_max=35, t_max=42,
              water_min_mm=300, water_max_mm=500, days_min=80, days_max=120,
              ph_min=5.5, ph_max=8.0, gdd_base_c=10, gdd_maturity=1300,
              drought="high", note="Heat-loving oilseed; sensitive to waterlogging."),
        _crop("cotton", "Cotton", "🌿",
              tropical=(4, 5, 6), subtropical_n=(4, 5, 6), subtropical_s=(10, 11, 12),
              temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=15, t_opt_min=25, t_opt_max=35, t_max=42,
              water_min_mm=500, water_max_mm=900, days_min=140, days_max=180,
              ph_min=5.5, ph_max=8.0, gdd_base_c=15, gdd_maturity=2200,
              drought="moderate", note="Long season; avoid late planting that pushes harvest into rain."),
        _crop("tomato", "Tomato", "🍅",
              tropical=(3, 4, 5, 6, 7, 8, 9), subtropical_n=(3, 4, 5, 6, 7, 8, 9),
              subtropical_s=(10, 11, 12, 1, 2, 3), temperate_n=(4, 5, 6), temperate_s=(10, 11, 12),
              t_min=10, t_opt_min=18, t_opt_max=28, t_max=35,
              water_min_mm=400, water_max_mm=600, days_min=70, days_max=100,
              ph_min=5.5, ph_max=7.0, gdd_base_c=10, gdd_maturity=1200,
              drought="low", note="Fruit vegetable; steady moisture prevents blossom-end rot."),
        _crop("onion", "Onion", "🧅",
              tropical=(10, 11, 12, 1, 2), subtropical_n=(10, 11, 12, 1, 2),
              subtropical_s=(4, 5, 6, 7), temperate_n=(3, 4, 5), temperate_s=(9, 10, 11),
              t_min=5, t_opt_min=15, t_opt_max=25, t_max=32,
              water_min_mm=350, water_max_mm=550, days_min=90, days_max=150,
              ph_min=6.0, ph_max=7.5, gdd_base_c=5, gdd_maturity=1100,
              drought="low", note="Bulb crop; stop irrigation near maturity."),
        _crop("pepper", "Pepper (chilli)", "🌶️",
              tropical=(3, 4, 5, 6, 7, 8, 9), subtropical_n=(3, 4, 5, 6, 7, 8, 9),
              subtropical_s=(10, 11, 12, 1, 2, 3), temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=12, t_opt_min=20, t_opt_max=30, t_max=35,
              water_min_mm=400, water_max_mm=600, days_min=90, days_max=120,
              ph_min=5.5, ph_max=7.0, gdd_base_c=10, gdd_maturity=1300,
              drought="low", note="Sensitive to water stress at flowering and fruit set."),
        _crop("okra", "Okra", "🌿",
              tropical=(4, 5, 6, 7), subtropical_n=(4, 5, 6, 7),
              subtropical_s=(10, 11, 12, 1), temperate_n=(5, 6, 7), temperate_s=(11, 12, 1),
              t_min=15, t_opt_min=24, t_opt_max=32, t_max=38,
              water_min_mm=300, water_max_mm=500, days_min=50, days_max=70,
              ph_min=5.5, ph_max=7.5, gdd_base_c=10, gdd_maturity=900,
              drought="moderate", note="Fast vegetable crop; pick pods every few days."),
        _crop("cabbage", "Cabbage", "🥬",
              tropical=(10, 11, 12, 1, 2), subtropical_n=(9, 10, 11, 12, 1, 2),
              subtropical_s=(3, 4, 5, 6, 7, 8), temperate_n=(4, 5, 6, 7), temperate_s=(10, 11, 12),
              t_min=4, t_opt_min=15, t_opt_max=22, t_max=30,
              water_min_mm=350, water_max_mm=500, days_min=70, days_max=120,
              ph_min=6.0, ph_max=7.5, gdd_base_c=5, gdd_maturity=1100,
              drought="low", note="Cool-season brassica; heat causes loose heads."),
        _crop("potato", "Potato", "🥔",
              tropical=(10, 11, 12, 1, 2), subtropical_n=(10, 11, 12, 1, 2),
              subtropical_s=(4, 5, 6, 7), temperate_n=(4, 5, 6), temperate_s=(10, 11, 12),
              t_min=5, t_opt_min=15, t_opt_max=22, t_max=30,
              water_min_mm=400, water_max_mm=600, days_min=90, days_max=120,
              ph_min=5.0, ph_max=6.5, gdd_base_c=5, gdd_maturity=1200,
              drought="low", note="Tuber crop; avoid water stress during tuber bulking."),
        _crop("sweet_potato", "Sweet potato", "🍠",
              tropical=(3, 4, 5, 6, 7, 8), subtropical_n=(4, 5, 6),
              subtropical_s=(10, 11, 12), temperate_n=(5, 6), temperate_s=(11, 12),
              t_min=12, t_opt_min=22, t_opt_max=30, t_max=38,
              water_min_mm=400, water_max_mm=700, days_min=90, days_max=150,
              ph_min=5.0, ph_max=6.5, gdd_base_c=10, gdd_maturity=1500,
              drought="moderate", note="Vigorous ground cover; good for erosion-prone plots."),
        _crop("wheat", "Wheat", "🌾",
              tropical=(11, 12, 1), subtropical_n=(10, 11, 12, 1), subtropical_s=(5, 6),
              temperate_n=(9, 10, 11, 3, 4), temperate_s=(4, 5, 6),
              t_min=3, t_opt_min=15, t_opt_max=22, t_max=30,
              water_min_mm=400, water_max_mm=650, days_min=100, days_max=150,
              ph_min=6.0, ph_max=7.5, gdd_base_c=5, gdd_maturity=1400,
              drought="moderate", note="Cool-season cereal; vernalisation needs vary by variety."),
        _crop("barley", "Barley", "🌾",
              tropical=(11, 12, 1), subtropical_n=(10, 11, 12, 1), subtropical_s=(5, 6),
              temperate_n=(9, 10, 11, 3, 4), temperate_s=(4, 5, 6),
              t_min=3, t_opt_min=14, t_opt_max=20, t_max=28,
              water_min_mm=350, water_max_mm=550, days_min=90, days_max=130,
              ph_min=6.0, ph_max=8.0, gdd_base_c=5, gdd_maturity=1200,
              drought="high", note="Tolerates poorer soils and salinity better than wheat."),
        _crop("sugarcane", "Sugarcane", "🎋",
              tropical=(2, 3, 4, 5, 6, 7, 8), subtropical_n=(3, 4, 5),
              subtropical_s=(9, 10, 11),
              t_min=15, t_opt_min=25, t_opt_max=35, t_max=42,
              water_min_mm=1200, water_max_mm=1800, days_min=300, days_max=365,
              ph_min=5.5, ph_max=7.5, gdd_base_c=15, gdd_maturity=3500,
              drought="moderate", note="Long-cycle industrial crop; plan mill delivery."),
        _crop("banana", "Banana", "🍌",
              tropical=(3, 4, 5, 6, 7, 8, 9, 10), subtropical_n=(4, 5, 6),
              subtropical_s=(10, 11, 12),
              t_min=15, t_opt_min=25, t_opt_max=32, t_max=40,
              water_min_mm=900, water_max_mm=1500, days_min=270, days_max=365,
              ph_min=5.5, ph_max=7.0, gdd_base_c=15, gdd_maturity=3000,
              drought="low", note="Perennial; wind and drought damage bunches."),
        _crop("cocoa", "Cocoa", "🍫",
              tropical=(4, 5, 6, 7, 8, 9, 10),
              t_min=18, t_opt_min=25, t_opt_max=32, t_max=38,
              water_min_mm=1200, water_max_mm=2000, days_min=365, days_max=540,
              ph_min=5.5, ph_max=7.0, gdd_base_c=15, gdd_maturity=4000,
              drought="low", note="Perennial shade crop; establishment needs shelter."),
        _crop("coffee", "Coffee (arabica/robusta)", "☕",
              tropical=(3, 4, 5, 6, 7, 8, 9, 10), subtropical_n=(4, 5, 6),
              subtropical_s=(10, 11, 12),
              t_min=12, t_opt_min=20, t_opt_max=28, t_max=35,
              water_min_mm=1000, water_max_mm=1800, days_min=365, days_max=540,
              ph_min=5.5, ph_max=6.5, gdd_base_c=15, gdd_maturity=3800,
              drought="low", note="Perennial; arabica prefers cooler highlands, robusta warmer lowlands."),
        _crop("oil_palm", "Oil palm", "🌴",
              tropical=tuple(range(1, 13)),
              t_min=18, t_opt_min=26, t_opt_max=34, t_max=40,
              water_min_mm=1500, water_max_mm=2500, days_min=365, days_max=540,
              ph_min=4.5, ph_max=6.5, gdd_base_c=15, gdd_maturity=4500,
              drought="low", note="Perennial estate crop; requires high humidity and deep soils."),
        _crop("beans", "Common beans", "🫘",
              tropical=(3, 4, 5, 6, 7, 8), subtropical_n=(4, 5, 6, 7),
              subtropical_s=(10, 11, 12, 1), temperate_n=(5, 6, 7), temperate_s=(11, 12, 1),
              t_min=8, t_opt_min=18, t_opt_max=28, t_max=35,
              water_min_mm=300, water_max_mm=500, days_min=60, days_max=90,
              ph_min=5.5, ph_max=7.0, gdd_base_c=10, gdd_maturity=1000,
              drought="moderate", note="Legume; avoid overhead irrigation at flowering to reduce disease."),
        _crop("chickpea", "Chickpea", "🫘",
              tropical=(10, 11, 12, 1), subtropical_n=(10, 11, 12, 1),
              subtropical_s=(5, 6), temperate_n=(4, 5), temperate_s=(10, 11),
              t_min=5, t_opt_min=18, t_opt_max=26, t_max=32,
              water_min_mm=300, water_max_mm=450, days_min=90, days_max=120,
              ph_min=6.0, ph_max=8.0, gdd_base_c=5, gdd_maturity=1300,
              drought="high", note="Cool-season legume; good for dryland rotations."),
        _crop("sunflower", "Sunflower", "🌻",
              tropical=(3, 4, 5, 6, 7), subtropical_n=(4, 5, 6), subtropical_s=(10, 11, 12),
              temperate_n=(4, 5, 6), temperate_s=(10, 11, 12),
              t_min=5, t_opt_min=18, t_opt_max=28, t_max=35,
              water_min_mm=400, water_max_mm=600, days_min=90, days_max=120,
              ph_min=5.5, ph_max=8.0, gdd_base_c=6, gdd_maturity=1500,
              drought="moderate", note="Oilseed; deep roots, but yield drops sharply under drought."),
        _crop("tea", "Tea", "🍵",
              tropical=(3, 4, 5, 6, 7, 8, 9, 10), subtropical_n=(3, 4, 5, 6),
              subtropical_s=(10, 11, 12),
              t_min=10, t_opt_min=18, t_opt_max=26, t_max=32,
              water_min_mm=1200, water_max_mm=2000, days_min=365, days_max=540,
              ph_min=4.5, ph_max=5.5, gdd_base_c=10, gdd_maturity=3000,
              drought="low", note="Perennial; acid soils and reliable rainfall/highland mist."),
        _crop("mango", "Mango", "🥭",
              tropical=(3, 4, 5, 6, 7, 8, 9), subtropical_n=(4, 5, 6),
              subtropical_s=(10, 11, 12),
              t_min=15, t_opt_min=24, t_opt_max=32, t_max=40,
              water_min_mm=750, water_max_mm=1500, days_min=365, days_max=540,
              ph_min=5.5, ph_max=7.5, gdd_base_c=15, gdd_maturity=3500,
              drought="high", note="Perennial tree; a dry spell before flowering can help fruit set."),
        _crop("avocado", "Avocado", "🥑",
              tropical=(3, 4, 5, 6, 7, 8, 9), subtropical_n=(4, 5, 6),
              subtropical_s=(10, 11, 12),
              t_min=10, t_opt_min=20, t_opt_max=28, t_max=34,
              water_min_mm=800, water_max_mm=1200, days_min=365, days_max=540,
              ph_min=5.5, ph_max=6.5, gdd_base_c=10, gdd_maturity=3000,
              drought="low", note="Perennial tree; needs well-drained soil and steady moisture."),
    ]
}


# --------------------------------------------------------------------
# Soil handling
# --------------------------------------------------------------------
SOIL_TEST_FIELDS = {
    "ph": "pH (water)",
    "organic_matter_pct": "Organic matter (%)",
    "nitrogen_mg_kg": "Nitrogen, N (mg/kg)",
    "phosphorus_mg_kg": "Phosphorus, P (mg/kg)",
    "potassium_mg_kg": "Potassium, K (mg/kg)",
    "texture": "Texture class",
    "depth_cm": "Sample depth (cm)",
}

TEXTURES = ("Sandy", "Loamy sand", "Sandy loam", "Loam", "Clay loam", "Clay", "Silt loam", "Unknown")


def normalise_soil_test(
    *,
    ph: float | None = None,
    organic_matter_pct: float | None = None,
    nitrogen_mg_kg: float | None = None,
    phosphorus_mg_kg: float | None = None,
    potassium_mg_kg: float | None = None,
    texture: str | None = None,
    depth_cm: float | None = None,
) -> dict:
    """Validate a farmer-entered soil test; return a normalised dict.

    Only values the farmer actually supplied are stored.  Out-of-range
    values are reported as warnings, never silently "corrected".
    """
    warnings: list[str] = []
    out: dict[str, Any] = {
        "measured": True,
        "source": "farmer_soil_test",
        "ph": None,
        "organic_matter_pct": None,
        "nitrogen_mg_kg": None,
        "phosphorus_mg_kg": None,
        "potassium_mg_kg": None,
        "texture": texture or "Unknown",
        "depth_cm": None,
        "warnings": warnings,
    }

    def _set(name: str, value: Any, low: float, high: float) -> None:
        if value is None:
            return
        try:
            v = float(value)
        except (TypeError, ValueError):
            warnings.append(f"{name} is not a number; ignored.")
            return
        if not (low <= v <= high):
            warnings.append(f"{name}={v:g} is outside the expected {low:g}–{high:g} range; check the lab report.")
            return
        out[name] = round(v, 3)

    _set("ph", ph, 0.0, 14.0)
    _set("organic_matter_pct", organic_matter_pct, 0.0, 100.0)
    _set("nitrogen_mg_kg", nitrogen_mg_kg, 0.0, 10000.0)
    _set("phosphorus_mg_kg", phosphorus_mg_kg, 0.0, 10000.0)
    _set("potassium_mg_kg", potassium_mg_kg, 0.0, 10000.0)
    _set("depth_cm", depth_cm, 0.0, 300.0)

    if out["texture"] not in TEXTURES:
        warnings.append("Unknown texture class; stored as 'Unknown'.")
        out["texture"] = "Unknown"
    return out


def soil_auto_profile(
    current: dict,
    hourly: pd.DataFrame | None = None,
    nasa_frame: pd.DataFrame | None = None,
) -> dict:
    """Build a soil profile from *available* model/satellite data only.

    Deliberately leaves pH/N/P/K/organic matter/texture as ``None`` —
    weather models do not measure soil chemistry.
    """
    profile: dict[str, Any] = {
        "measured": False,
        "source": "available_model_data",
        "ph": None,
        "organic_matter_pct": None,
        "nitrogen_mg_kg": None,
        "phosphorus_mg_kg": None,
        "potassium_mg_kg": None,
        "texture": None,
        "depth_cm": None,
        "soil_moisture_0_7": safe_float(current.get("soil_moisture_0_to_7cm")),
        "soil_temperature_0cm": safe_float(current.get("soil_temperature_0cm")),
        "soil_moisture_7_28": None,
        "soil_temperature_6cm": None,
        "root_zone_wetness": None,
        "surface_wetness": None,
        "rain_last_7d_mm": None,
        "missing": ["pH", "nitrogen (N)", "phosphorus (P)", "potassium (K)",
                    "organic matter", "texture"],
    }
    if hourly is not None and not hourly.empty:
        for src, dst in (
            ("soil_moisture_0_to_7cm", "soil_moisture_0_7"),
            ("soil_moisture_7_to_28cm", "soil_moisture_7_28"),
            ("soil_temperature_0cm", "soil_temperature_0cm"),
            ("soil_temperature_6cm", "soil_temperature_6cm"),
        ):
            if src in hourly.columns:
                series = pd.to_numeric(hourly[src], errors="coerce").dropna()
                if not series.empty and profile.get(dst) is None:
                    profile[dst] = float(series.iloc[0])
    if nasa_frame is not None and not nasa_frame.empty:
        for src, dst in (
            ("GWETROOT", "root_zone_wetness"),
            ("GWETTOP", "surface_wetness"),
        ):
            if src in nasa_frame.columns:
                series = pd.to_numeric(nasa_frame[src], errors="coerce").dropna()
                if not series.empty:
                    profile[dst] = float(series.mean())
        if "PRECTOTCORR" in nasa_frame.columns:
            series = pd.to_numeric(nasa_frame["PRECTOTCORR"], errors="coerce").dropna()
            if not series.empty:
                profile["rain_last_7d_mm"] = float(series.tail(7).sum())
    return profile


# --------------------------------------------------------------------
# Crop scoring
# --------------------------------------------------------------------
def _temperature_component(crop: Crop, t: float | None) -> tuple[float, str | None, str | None]:
    if t is None:
        return 12.0, None, "Air temperature unavailable; temperature credit is neutral."
    if crop.t_opt_min <= t <= crop.t_opt_max:
        return 30.0, f"Air temperature {t:.1f} °C is within the optimal {crop.t_opt_min:.0f}–{crop.t_opt_max:.0f} °C band.", None
    if crop.t_min <= t <= crop.t_max:
        return 15.0, f"Air temperature {t:.1f} °C is outside the optimal band but within the crop's tolerance.", \
            f"Temperature is marginal for {crop.name}."
    return 0.0, None, f"Air temperature {t:.1f} °C is outside the tolerated {crop.t_min:.0f}–{crop.t_max:.0f} °C range."


def _water_component(
    soil_moisture: float | None,
    rain_next_7_mm: float | None,
) -> tuple[float, str | None, str | None]:
    if soil_moisture is not None:
        sm = float(soil_moisture)
        if 0.12 <= sm <= 0.35:
            return 20.0, f"Modelled soil moisture {sm:.3f} m³/m³ is in a workable range for sowing.", None
        if 0.08 <= sm < 0.12:
            return 13.0, f"Modelled soil moisture {sm:.3f} m³/m³ is low; wait for rain or irrigate before sowing.", \
                "Soil moisture is low for reliable establishment."
        if sm > 0.35:
            return 12.0, f"Modelled soil moisture {sm:.3f} m³/m³ is high; check drainage before traffic/sowing.", \
                "Very wet soil — waterlogging and compaction risk."
        return 6.0, f"Modelled soil moisture {sm:.3f} m³/m³ is very low.", "Very dry soil — establishment risk without irrigation."
    if rain_next_7_mm is not None:
        r = float(rain_next_7_mm)
        if r >= 20:
            return 20.0, f"{r:.0f} mm of rain is forecast in the next 7 days.", None
        if r >= 5:
            return 14.0, f"{r:.0f} mm of rain is forecast in the next 7 days.", None
        if r >= 1:
            return 8.0, f"Only {r:.0f} mm of rain is forecast in the next 7 days.", "Limited rainfall for establishment."
        return 4.0, "Almost no rain is forecast in the next 7 days.", "Dry week ahead — irrigation may be needed."
    return 8.0, None, "No soil-moisture or rainfall data available; water credit is neutral."


def _ph_component(crop: Crop, ph: float | None) -> tuple[float, str | None, str | None]:
    if ph is None:
        return 7.5, None, "pH not tested — a neutral credit is used; a soil test would sharpen this."
    p = float(ph)
    if crop.ph_min <= p <= crop.ph_max:
        return 15.0, f"Soil pH {p:.1f} is within the crop's {crop.ph_min:.1f}–{crop.ph_max:.1f} range.", None
    if crop.ph_min - 0.7 <= p <= crop.ph_max + 0.7:
        return 8.0, f"Soil pH {p:.1f} is slightly outside the ideal {crop.ph_min:.1f}–{crop.ph_max:.1f} range.", \
            "pH is marginal; lime or acidifying amendments may be needed."
    return 0.0, None, f"Soil pH {p:.1f} is outside the crop's {crop.ph_min:.1f}–{crop.ph_max:.1f} range."


def score_crop(
    crop: Crop,
    *,
    zone: str,
    month: int,
    temperature_c: float | None = None,
    soil_moisture: float | None = None,
    rain_next_7_mm: float | None = None,
    ph: float | None = None,
) -> dict:
    """Score a crop for *right now* using transparent components (0–100)."""
    score = 0.0
    reasons: list[str] = []
    warnings: list[str] = []

    window = crop.zones.get(zone, ())
    if month in window:
        score += 35
        reasons.append(f"{MONTH_NAMES[month - 1]} is inside the indicative planting window ({month_list(window)}).")
    elif window:
        warnings.append(f"Outside the indicative planting window ({month_list(window)}) for this zone.")
    else:
        warnings.append("No generic planting window is defined for this zone; treat as a trial only.")

    t_score, t_reason, t_warn = _temperature_component(crop, temperature_c)
    score += t_score
    if t_reason:
        reasons.append(t_reason)
    if t_warn:
        warnings.append(t_warn)

    w_score, w_reason, w_warn = _water_component(soil_moisture, rain_next_7_mm)
    score += w_score
    if w_reason:
        reasons.append(w_reason)
    if w_warn:
        warnings.append(w_warn)

    p_score, p_reason, p_warn = _ph_component(crop, ph)
    score += p_score
    if p_reason:
        reasons.append(p_reason)
    if p_warn:
        warnings.append(p_warn)

    score = round(min(100.0, max(0.0, score)), 1)
    if score >= 75:
        label = "Strong match"
    elif score >= 55:
        label = "Moderate match"
    elif score >= 35:
        label = "Marginal"
    else:
        label = "Not recommended now"

    return {
        "crop": crop,
        "key": crop.key,
        "name": crop.name,
        "emoji": crop.emoji,
        "score": score,
        "label": label,
        "reasons": reasons,
        "warnings": warnings,
        "planting_window": month_list(window),
        "days_to_maturity": crop.days_mid,
        "water_need_mm": crop.water_mid_mm,
        "ph_range": f"{crop.ph_min:.1f}–{crop.ph_max:.1f}",
        "drought": crop.drought,
        "note": crop.note,
        "perennial": crop.days_mid >= 300,
    }


def rank_crops(
    *,
    latitude: float | None,
    month: int,
    temperature_c: float | None = None,
    soil_moisture: float | None = None,
    rain_next_7_mm: float | None = None,
    ph: float | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Rank every crop in the database for the current zone/month."""
    zone = climate_zone(latitude)
    scored = [
        score_crop(
            crop, zone=zone, month=month,
            temperature_c=temperature_c,
            soil_moisture=soil_moisture,
            rain_next_7_mm=rain_next_7_mm,
            ph=ph,
        )
        for crop in CROP_DATABASE.values()
    ]
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[:limit] if limit else scored


# --------------------------------------------------------------------
# Water balance / growing degree days / stress indicators
# --------------------------------------------------------------------
def _ensure_time(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        return pd.DataFrame()
    out = frame.copy()
    if "time" in out.columns:
        out["time"] = pd.to_datetime(out["time"], errors="coerce")
        out = out.dropna(subset=["time"])
        out["date"] = out["time"].dt.date
    elif "date" in out.columns:
        out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.date
    return out


def daily_water_balance(hourly: pd.DataFrame) -> pd.DataFrame:
    """Aggregate hourly rain/ET₀/soil data to daily water balance.

    Missing ET₀ is left as NaN — we do not substitute an invented value.
    """
    frame = _ensure_time(hourly)
    if frame.empty:
        return pd.DataFrame()
    aggregations: dict[str, tuple[str, str]] = {}
    if "precipitation" in frame.columns:
        aggregations["rain_mm"] = ("precipitation", "sum")
    if "et0_fao_evapotranspiration" in frame.columns:
        aggregations["et0_mm"] = ("et0_fao_evapotranspiration", "sum")
    if "soil_moisture_0_to_7cm" in frame.columns:
        aggregations["soil_moisture"] = ("soil_moisture_0_to_7cm", "mean")
    if "soil_temperature_0cm" in frame.columns:
        aggregations["soil_temperature"] = ("soil_temperature_0cm", "mean")
    if "temperature_2m" in frame.columns:
        aggregations["temp_mean"] = ("temperature_2m", "mean")
    if "relative_humidity_2m" in frame.columns:
        aggregations["rh_mean"] = ("relative_humidity_2m", "mean")
    if not aggregations:
        return pd.DataFrame()
    out = frame.groupby("date", as_index=False).agg(**aggregations)
    if "rain_mm" in out.columns and "et0_mm" in out.columns:
        out["water_balance_mm"] = out["rain_mm"] - out["et0_mm"]
        out["cumulative_balance_mm"] = out["water_balance_mm"].cumsum()
    return out


def daily_gdd(daily_frame: pd.DataFrame | None, base_c: float = 10.0) -> pd.DataFrame:
    """Daily growing degree days from daily max/min (fallback: hourly mean)."""
    if daily_frame is not None and not daily_frame.empty and \
            {"temperature_2m_max", "temperature_2m_min"}.issubset(daily_frame.columns):
        frame = daily_frame.copy()
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.date
        tmax = pd.to_numeric(frame["temperature_2m_max"], errors="coerce")
        tmin = pd.to_numeric(frame["temperature_2m_min"], errors="coerce")
        frame["gdd"] = ((tmax + tmin) / 2.0 - base_c).clip(lower=0)
        return frame[["date", "gdd"]].dropna(subset=["date"]).reset_index(drop=True)
    return pd.DataFrame()


def gdd_from_hourly(hourly: pd.DataFrame, base_c: float = 10.0) -> pd.DataFrame:
    """Daily GDD from hourly temperature (mean method)."""
    frame = _ensure_time(hourly)
    if frame.empty or "temperature_2m" not in frame.columns:
        return pd.DataFrame()
    frame["temperature_2m"] = pd.to_numeric(frame["temperature_2m"], errors="coerce")
    out = frame.groupby("date", as_index=False).agg(temp_mean=("temperature_2m", "mean"))
    out["gdd"] = (out["temp_mean"] - base_c).clip(lower=0)
    return out[["date", "gdd"]]


def gdd_summary(
    daily_frame: pd.DataFrame | None,
    hourly: pd.DataFrame,
    base_c: float = 10.0,
    maturity_gdd: float | None = None,
) -> dict:
    """Summarise forecast GDD accumulation and a thermal-time maturity estimate."""
    gdd = daily_gdd(daily_frame, base_c)
    if gdd.empty:
        gdd = gdd_from_hourly(hourly, base_c)
    if gdd.empty:
        return {"total": None, "mean_daily": None, "days": 0, "estimated_days_to_maturity": None, "base_c": base_c}
    values = pd.to_numeric(gdd["gdd"], errors="coerce").dropna()
    total = float(values.sum())
    mean_daily = float(values.mean()) if not values.empty else 0.0
    estimated = None
    if maturity_gdd and mean_daily > 0:
        estimated = int(round(maturity_gdd / mean_daily))
    return {
        "total": total,
        "mean_daily": mean_daily,
        "days": int(len(values)),
        "estimated_days_to_maturity": estimated,
        "base_c": base_c,
        "series": gdd,
    }


def leaf_wetness_hours(hourly: pd.DataFrame) -> int:
    """Approximate leaf-wetness hours (RH ≥ 90 % or T−T_d ≤ 1 °C)."""
    frame = _ensure_time(hourly)
    if frame.empty:
        return 0
    rh = pd.to_numeric(frame.get("relative_humidity_2m"), errors="coerce")
    t = pd.to_numeric(frame.get("temperature_2m"), errors="coerce")
    td = pd.to_numeric(frame.get("dew_point_2m"), errors="coerce")
    wet = (rh >= 90) | ((t - td) <= 1.0)
    precip = pd.to_numeric(frame.get("precipitation"), errors="coerce")
    if precip is not None:
        wet = wet & ~(precip >= 0.5)
    return int(wet.fillna(False).sum())


def heat_stress_hours(hourly: pd.DataFrame, threshold_c: float = 35.0) -> int:
    frame = _ensure_time(hourly)
    if frame.empty or "temperature_2m" not in frame.columns:
        return 0
    t = pd.to_numeric(frame["temperature_2m"], errors="coerce")
    return int((t >= threshold_c).fillna(False).sum())


def longest_dry_spell(daily_rain: pd.DataFrame, threshold_mm: float = 1.0) -> int:
    """Longest run of consecutive days below ``threshold_mm``."""
    if daily_rain is None or daily_rain.empty:
        return 0
    column = "rainfall_mm" if "rainfall_mm" in daily_rain.columns else "rain_mm"
    if column not in daily_rain.columns:
        return 0
    values = pd.to_numeric(daily_rain[column], errors="coerce").fillna(0.0)
    longest = current = 0
    for value in values:
        if value < threshold_mm:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return int(longest)


def aridity_index(rain_mm: float | None, et0_mm: float | None) -> float | None:
    """Simple rainfall / reference-ET₀ ratio (not a formal UNEP index)."""
    if rain_mm is None or et0_mm is None or et0_mm <= 0:
        return None
    return round(float(rain_mm) / float(et0_mm), 3)


def aridity_label(index: float | None) -> str:
    if index is None:
        return "unavailable"
    if index < 0.05:
        return "hyper-arid"
    if index < 0.20:
        return "arid"
    if index < 0.50:
        return "semi-arid"
    if index < 0.65:
        return "dry sub-humid"
    return "humid"


def agro_indicators(
    current: dict,
    hourly: pd.DataFrame,
    daily_frame: pd.DataFrame | None,
    daily_rain: pd.DataFrame | None = None,
) -> dict:
    """Assemble the headline agrometeorological indicators."""
    balance = daily_water_balance(hourly)
    rain_7 = et0_7 = balance_7 = None
    if not balance.empty:
        rain_series = balance.get("rain_mm")
        et0_series = balance.get("et0_mm")
        if rain_series is not None:
            rain_7 = float(pd.to_numeric(rain_series, errors="coerce").head(7).sum())
        if et0_series is not None:
            et0_7 = float(pd.to_numeric(et0_series, errors="coerce").head(7).sum())
        if rain_7 is not None and et0_7 is not None:
            balance_7 = rain_7 - et0_7

    et0_today = None
    if daily_frame is not None and not daily_frame.empty and "et0_fao_evapotranspiration" in daily_frame.columns:
        et0_today = safe_float(daily_frame["et0_fao_evapotranspiration"].iloc[0])
    elif not balance.empty and "et0_mm" in balance.columns:
        et0_today = safe_float(balance["et0_mm"].iloc[0])

    gdd = gdd_summary(daily_frame, hourly, base_c=10.0)
    return {
        "et0_today_mm": et0_today,
        "rain_7d_mm": rain_7,
        "et0_7d_mm": et0_7,
        "balance_7d_mm": balance_7,
        "aridity_index": aridity_index(rain_7, et0_7),
        "aridity_label": aridity_label(aridity_index(rain_7, et0_7)),
        "gdd_10c_total": gdd["total"],
        "gdd_10c_mean_daily": gdd["mean_daily"],
        "gdd_series": gdd.get("series"),
        "heat_stress_hours": heat_stress_hours(hourly),
        "leaf_wetness_hours": leaf_wetness_hours(hourly),
        "dry_spell_days": longest_dry_spell(daily_rain),
        "soil_moisture": safe_float(current.get("soil_moisture_0_to_7cm")),
        "soil_temperature": safe_float(current.get("soil_temperature_0cm")),
        "shortwave_radiation": safe_float(current.get("shortwave_radiation")),
        "vpd_kpa": safe_float(current.get("vapour_pressure_deficit")),
        "water_balance": balance,
    }


# --------------------------------------------------------------------
# Field timeline + crop calendar
# --------------------------------------------------------------------
CROP_STAGES = (
    ("Land prep & sowing", 0.00, 0.08),
    ("Emergence", 0.08, 0.18),
    ("Vegetative growth", 0.18, 0.45),
    ("Flowering", 0.45, 0.65),
    ("Grain / fruit fill", 0.65, 0.85),
    ("Maturity & harvest", 0.85, 1.00),
)


def crop_timeline(
    crop: Crop,
    planting_date: date,
    maturity_days: int | None = None,
) -> list[dict]:
    """Indicative stage calendar from sowing to harvest."""
    total = int(maturity_days or crop.days_mid)
    stages: list[dict] = []
    for name, start_fraction, end_fraction in CROP_STAGES:
        start_day = int(round(total * start_fraction))
        end_day = int(round(total * end_fraction))
        stages.append({
            "stage": name,
            "start": planting_date + timedelta(days=start_day),
            "end": planting_date + timedelta(days=end_day),
            "start_day": start_day,
            "end_day": end_day,
            "duration_days": max(0, end_day - start_day),
        })
    return stages


def field_timeline(
    hourly: pd.DataFrame,
    daily_frame: pd.DataFrame | None = None,
    days: int = 14,
) -> pd.DataFrame:
    """Build the next-``days`` field timeline (rain, ET₀, balance, GDD)."""
    balance = daily_water_balance(hourly)
    if balance.empty:
        return pd.DataFrame()
    timeline = balance.copy()

    if daily_frame is not None and not daily_frame.empty and "date" in daily_frame.columns:
        daily = daily_frame.copy()
        daily["date"] = pd.to_datetime(daily["date"], errors="coerce").dt.date
        keep = [c for c in (
            "date", "temperature_2m_max", "temperature_2m_min",
            "precipitation_probability_max", "wind_speed_10m_max",
            "et0_fao_evapotranspiration", "shortwave_radiation_sum",
        ) if c in daily.columns]
        timeline = timeline.merge(daily[keep], on="date", how="left")

    gdd = daily_gdd(daily_frame, 10.0)
    if gdd.empty:
        gdd = gdd_from_hourly(hourly, 10.0)
    if not gdd.empty:
        timeline = timeline.merge(gdd, on="date", how="left")

    if "gdd" in timeline.columns:
        timeline["gdd_cumulative"] = timeline["gdd"].fillna(0).cumsum()

    def _risk(row: pd.Series) -> str:
        rain = safe_float(row.get("rain_mm")) or 0.0
        et0 = safe_float(row.get("et0_mm")) or 0.0
        tmax = safe_float(row.get("temperature_2m_max"))
        if rain >= 20:
            return "Heavy rain / waterlogging"
        if tmax is not None and tmax >= 35:
            return "Heat stress"
        if rain <= 0.5 and et0 >= 4:
            return "Dry — irrigation likely"
        if rain >= 5:
            return "Good planting moisture"
        return "OK"

    timeline["field_flag"] = timeline.apply(_risk, axis=1)
    return timeline.head(int(days)).reset_index(drop=True)


def irrigation_advice(balance_7d_mm: float | None, soil_moisture: float | None) -> str:
    """Plain-language irrigation hint (not a prescription)."""
    if balance_7d_mm is None and soil_moisture is None:
        return "No water-balance data available; inspect the field before irrigating."
    if soil_moisture is not None and soil_moisture < 0.08:
        return "Modelled surface soil is very dry. Check the root zone and irrigate if the crop is at a sensitive stage."
    if balance_7d_mm is not None and balance_7d_mm < -15:
        return "Forecast ET₀ exceeds rainfall by a wide margin. Expect increasing irrigation demand."
    if balance_7d_mm is not None and balance_7d_mm > 20:
        return "Rainfall is forecast to exceed ET₀. Check drainage and avoid field traffic on wet soil."
    return "The forecast water balance is roughly neutral; keep monitoring the root zone."
