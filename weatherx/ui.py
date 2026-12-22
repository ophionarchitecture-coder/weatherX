"""Streamlit presentation layer for OPHION METEO.

Pure logic lives in sibling modules; this file only renders.  The app
is explicit that all values are **model estimates**, never invented,
and never presented as station observations.
"""

from __future__ import annotations

import base64
import html
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from .advisory import generate_farmer_advisory
from .agro import (
    MONTH_NAMES,
    TEXTURES,
    ZONE_LABELS,
    agro_indicators,
    climate_zone,
    crop_timeline,
    field_timeline,
    gdd_summary,
    irrigation_advice,
    normalise_soil_test,
    rank_crops,
    soil_auto_profile,
)
from .config import (
    APP_NAME,
    APP_TAGLINE,
    APP_VERSION,
    CACHE_TTL_SECONDS,
    DEFAULT_FORECAST_DAYS,
    DEFAULT_RAIN_THRESHOLD_MM,
    APP_FOOTER,
    LOCATIONS,
    MAX_FORECAST_DAYS,
    MIN_FORECAST_DAYS,
    PROVIDER_NAME,
)
from .meteorology import (
    WEATHER_CODES,
    WEATHER_CODE_GROUPS,
    beaufort_scale,
    cardinal_direction,
    derived_thermodynamics,
    describe_weather_code,
    kmh_to_knots,
    kmh_to_ms,
    safe_float,
    wind_arrow,
)
from .avwx_obs import fetch_live_observation, observation_summary
from .net import scheduler_stats
from .generate import generate_metar_for_location, generate_synop_for_location
from .icons import compass_arrow, weather_icon
from .geo import geolocate, ip_based_location
from .provider import fetch_weather
from .rainfall import analyze_rainfall, create_daily_rainfall, period_summary
from .metar import decode_metar, encode_metar, fetch_live_metar
from .maps3d import render_3d_map
from .nasa_power import fetch_nasa_power, nasa_power_daily_frame
from .pwa import inject_pwa
from .scene import SCENE_UNKNOWN, scene_for_weather, scene_label
from .synop import (
    SYNOP_GROUPS_OMITTED,
    decode_synop,
    encode_synop_core,
    synop_breakdown,
)
from forecast_engine import narrator as fx_narrator
from forecast_engine.pipeline import build_hybrid_forecast, train_location_model


# Heavy optional dependencies are imported only when the feature that needs
# them is actually rendered. This keeps cold starts small on constrained hosts.
def comfort_indices(*args, **kwargs):
    from .meto_calc import comfort_indices as impl

    return impl(*args, **kwargs)


def ensemble_precipitation_figure(*args, **kwargs):
    from forecast_engine.charts import ensemble_precipitation_figure as impl

    return impl(*args, **kwargs)


def ensemble_temperature_figure(*args, **kwargs):
    from forecast_engine.charts import ensemble_temperature_figure as impl

    return impl(*args, **kwargs)


def rainfall_outlook_figure(*args, **kwargs):
    from forecast_engine.charts import rainfall_outlook_figure as impl

    return impl(*args, **kwargs)

# --------------------------------------------------------------------
# Shared honesty copy
# --------------------------------------------------------------------
MODEL_ESTIMATE_NOTE = (
    "Model-based estimate, not a direct station observation. "
    "Verify critical decisions against authoritative local meteorology."
)
PROVIDER_CAPTION = f"Provider: {PROVIDER_NAME} | Model-derived current conditions, not direct station readings."

CSS = """
<style>
    /* ---- real-weather-app layout ---- */
    .stApp { background: #0b1220; color: #e5e7eb; }
    [data-testid="stSidebar"] { background: #0e1829; border-right: 1px solid #1f3050; }
    [data-testid="stMetric"] {
        background: rgba(20, 34, 56, 0.72); border: 1px solid #263c57;
        padding: 16px; border-radius: 14px;
    }
    .block-container { padding-top: 1.2rem; }

    /* app header */
    .hero {
        padding: 22px 26px; border-radius: 18px;
        background: linear-gradient(120deg, rgba(20,43,69,.85), rgba(18,61,80,.85));
        border: 1px solid #28506b; margin-bottom: 18px;
    }
    .hero h1 { color: #ffffff; margin-bottom: 5px; font-size: 1.6rem; }
    .hero p { color: #b8d6e8; margin-bottom: 0; }

    /* weather hero (current conditions) */
    .wx-hero {
        padding: 26px 28px; border-radius: 22px; margin: 6px 0 18px 0;
        background: linear-gradient(160deg, rgba(18,52,84,.62), rgba(11,29,52,.72));
        border: 1px solid rgba(90,160,210,.35); backdrop-filter: blur(8px);
        box-shadow: 0 18px 50px rgba(0,0,0,.35);
    }
    .wx-loc { font-size: 1.05rem; color: #cfe3f5; font-weight: 600; letter-spacing:.2px; }
    .wx-time { color:#9bb4cf; font-size:.85rem; }
    .wx-temp-row { display:flex; align-items:center; gap:18px; margin:8px 0 4px 0; flex-wrap:wrap; }
    .wx-icon { font-size: 4.6rem; line-height: 1; filter: drop-shadow(0 4px 12px rgba(0,0,0,.4)); }
    .wx-temp { font-size: 4.2rem; font-weight: 800; color:#ffffff; line-height:1; }
    .wx-cond { font-size: 1.15rem; color:#d7e8f7; }
    .wx-feels { color:#9bb4cf; font-size:.95rem; }
    .wx-hilo { color:#cfe3f5; font-weight:600; }
    .wx-chips { display:flex; flex-wrap:wrap; gap:8px; margin-top:14px; }
    .wx-chip {
        background: rgba(255,255,255,.06); border:1px solid rgba(255,255,255,.10);
        border-radius:999px; padding:6px 12px; font-size:.82rem; color:#d7e8f7; white-space:nowrap;
    }

    /* hourly strip */
    .wx-hour {
        min-width: 78px; text-align:center; padding:12px 10px; border-radius:14px;
        background: rgba(20,34,56,.66); border:1px solid #22364f; margin-right:8px;
    }
    .wx-hour .t { color:#9bb4cf; font-size:.78rem; }
    .wx-hour .i { font-size:1.5rem; margin:6px 0; }
    .wx-hour .v { color:#ffffff; font-weight:700; }
    .wx-hour .p { color:#7dd3fc; font-size:.76rem; margin-top:4px; }

    /* daily forecast rows */
    .wx-day {
        display:flex; align-items:center; justify-content:space-between; gap:10px;
        padding:12px 14px; border-radius:12px; background: rgba(20,34,56,.55);
        border:1px solid #22364f; margin-bottom:8px;
    }
    .wx-day .name { font-weight:600; color:#e5e7eb; min-width:90px; }
    .wx-day .icon { font-size:1.3rem; }
    .wx-day .pop { color:#7dd3fc; font-size:.85rem; min-width:44px; text-align:center; }
    .wx-day .rng { font-weight:700; min-width:96px; text-align:right; color:#ffffff; }
    .wx-day .lo { color:#9bb4cf; font-weight:500; }

    /* metric cards */
    .wx-metric-grid { display:grid; grid-template-columns: repeat(auto-fit,minmax(150px,1fr)); gap:10px; margin-top:6px; }
    .wx-metric {
        background: rgba(20,34,56,.66); border:1px solid #22364f; border-radius:14px; padding:14px 16px;
    }
    .wx-metric .k { color:#9bb4cf; font-size:.78rem; text-transform:uppercase; letter-spacing:.5px; }
    .wx-metric .v { color:#ffffff; font-size:1.25rem; font-weight:700; margin-top:4px; }
    .wx-metric .s { color:#9bb4cf; font-size:.8rem; margin-top:2px; }

    .section-card { background: rgba(20,34,56,.66); padding:18px; border:1px solid #263c57; border-radius:12px; margin-bottom:12px; }
    .muted { color: #9caec2; font-size: 0.85rem; }
    div[data-testid="stAlert"] { border-radius: 10px; }
    code { color: #bae6fd; }
</style>
"""


# ====================================================================
# Small helpers
# ====================================================================
def display_metric(label: str, value: Any, suffix: str = "", help: str | None = None):
    if value is None:
        st.metric(label, "Unavailable", help=help)
    else:
        st.metric(label, f"{value}{suffix}", help=help)


def numeric_series(frame: pd.DataFrame, column: str) -> pd.Series:
    """Return a numeric Series for `column`, or empty Series if absent."""
    if frame is None or frame.empty or column not in frame.columns:
        return pd.Series(dtype="float64")
    return pd.to_numeric(frame[column], errors="coerce").dropna()


def _fmt(value: Any, ndigits: int = 1) -> str:
    number = safe_float(value)
    return "Unavailable" if number is None else f"{number:.{ndigits}f}"


def _cell(value: Any) -> str:
    """Stringify any value for a mixed-type key/value table (Arrow-safe)."""
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


def _fmt_or_dash(value: Any, ndigits: int = 1) -> str:
    """Numeric string or an em dash for missing values (for station tables)."""
    number = safe_float(value)
    return "—" if number is None else f"{number:.{ndigits}f}"


# ====================================================================
# Weather loading (cached)
# ====================================================================
# Last-known-good snapshot per (rounded lat, lon, forecast days) while live providers fail.
_LAST_KNOWN_GOOD: dict[tuple[float, float, int], dict] = {}


@st.cache_data(ttl=900, show_spinner=False)
def cached_weather(lat: float, lon: float, days: int) -> dict:
    """Open-Meteo fetch with a 15-minute cache keyed by rounded coords + days.

    Keeps a last-known-good snapshot per (rounded lat, lon, days) when the live
    provider fails or returns incomplete data, so the UI can degrade gracefully.
    """
    result = fetch_weather(round(lat, 2), round(lon, 2), days)
    key = (round(lat, 2), round(lon, 2), int(days))
    if result.get("status") != "success" or result.get("fallback"):
        last_good = _LAST_KNOWN_GOOD.get(key)
        if last_good is not None:
            snapshot = dict(last_good)
            snapshot["fallback"] = True
            snapshot["source"] = snapshot.get("source") or "last_known_good"
            snapshot["reason"] = result.get("reason") or "Live provider failed; serving last known good forecast."
            return snapshot
    elif result.get("status") == "success":
        _LAST_KNOWN_GOOD[key] = result
    return result


@st.cache_data(ttl=900, show_spinner=False)
def cached_nasa_power(lat: float, lon: float, days_back: int = 10) -> dict:
    """Recent NASA POWER agroclimatology (satellite/reanalysis, not a station)."""
    end = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y%m%d")
    return fetch_nasa_power(lat, lon, days_back=days_back, end=end)


@st.cache_data(ttl=900, show_spinner=False)
def cached_hybrid(lat: float, lon: float, days: int, use_ml: bool = True) -> dict:
    """Multi-model + climatology + optional ML + live-station hybrid forecast."""
    try:
        return build_hybrid_forecast(round(lat, 2), round(lon, 2), days, use_ml=use_ml)
    except Exception as error:  # never break the app for an optional layer
        return {
            "status": "unavailable",
            "reason": f"Hybrid engine error: {error}",
            "hybrid": pd.DataFrame(),
            "provenance": {"badge": "Unavailable", "layers": []},
            "scoreboard": {"status": "insufficient", "n": 0},
        }


@st.cache_data(ttl=900, show_spinner=False)
def cached_live_observation(lat: float, lon: float, include_taf: bool = False) -> dict:
    """Nearest live airport METAR (and optional TAF) via avwx, cached 15 minutes."""
    try:
        return fetch_live_observation(round(lat, 2), round(lon, 2), include_taf=include_taf)
    except Exception as error:  # optional layer: never break the page
        return {
            "status": "unavailable",
            "reason": f"Live observation error: {error}",
            "station": None,
            "observation": None,
            "taf": None,
        }


def safe_live_observation(
    lat: float | None, lon: float | None, include_taf: bool = False
) -> dict | None:
    """Cache-wrapped live observation that never raises and tolerates no coords."""
    if lat is None or lon is None:
        return None
    try:
        return cached_live_observation(float(lat), float(lon), bool(include_taf))
    except Exception as error:  # pragma: no cover - defensive
        return {
            "status": "unavailable",
            "reason": f"{type(error).__name__}: {error}",
            "station": None,
            "observation": None,
            "taf": None,
        }


@st.cache_data(ttl=3600, show_spinner=False)
def cached_train_model(lat: float, lon: float, days: int = 30) -> dict:
    """Train + cache a local MOS model (slow on first run, instant after)."""
    return train_location_model(lat, lon, days=days)


# ====================================================================
# Styling + page chrome
# ====================================================================
# Lifelike polish: smooth transitions, hover lift, animated hero, fade-in.
LIVELY_CSS = """
<style>
    /* transparent inner containers so the background image shows through */
    [data-testid="stAppViewContainer"], section.main, .block-container,
    [data-testid="stHeader"], .stApp { background: transparent; }

    /* smooth transitions */
    [data-testid="stMetric"], div[data-testid="stAlert"], .hero,
    .stButton > button, .stDownloadButton > button, div[data-testid="stForm"] {
        transition: transform .25s ease, box-shadow .25s ease, border-color .25s ease, filter .25s ease;
    }

    /* hover lift */
    [data-testid="stMetric"]:hover {
        transform: translateY(-3px);
        border-color: #38bdf8;
        box-shadow: 0 12px 32px rgba(0, 0, 0, .38);
    }
    .stButton > button:hover, .stDownloadButton > button:hover {
        transform: translateY(-1px); filter: brightness(1.08);
    }

    /* animated hero */
    .hero {
        background-size: 200% 200% !important;
        animation: heroShift 14s ease infinite;
    }
    @keyframes heroShift {
        0%   { background-position: 0% 50%; }
        50%  { background-position: 100% 50%; }
        100% { background-position: 0% 50%; }
    }

    /* gentle fade-in on render */
    .stApp { animation: appFade .55s ease; }
    @keyframes appFade { from { opacity: 0; } to { opacity: 1; } }

    /* metric accent */
    [data-testid="stMetric"] { backdrop-filter: blur(6px); }
    div[data-testid="stAlert"] { backdrop-filter: blur(4px); }
</style>
"""


_BG_EXTS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml"}


def _background_data_uri(scene: str | None = None) -> str | None:
    """Find a background image and inline it as a data URI.

    **Weather-conditional:** for `scene`, first look for
    `weather_<scene>.*` then `background_<scene>.*`; finally fall back
    to a default `background.*`.  Searched in `assets/`, `static/`,
    `weatherx/static/`.
    """
    here = Path(__file__).resolve().parent
    folders = [here / "assets", here.parent / "static", here / "static"]

    names: list[str] = []
    if scene:
        names += [f"weather_{scene}", f"background_{scene}"]
    names.append("background")

    def _load(path: Path) -> str | None:
        mime = _BG_EXTS.get(path.suffix.lower())
        if mime and path.is_file():
            return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
        return None

    for name in names:
        for folder in folders:
            if not folder.is_dir():
                continue
            for ext in _BG_EXTS:
                hit = _load(folder / f"{name}{ext}")
                if hit:
                    return hit
    # last resort: any background* in any folder
    for folder in folders:
        if folder.is_dir():
            for path in sorted(folder.glob("background*")):
                hit = _load(path)
                if hit:
                    return hit
    return None


_APP_CSS_FILE = Path(__file__).resolve().parent / "assets" / "app.css"


def _app_css() -> str:
    """Load the professional theme; fall back to inline CSS if missing."""
    try:
        return _APP_CSS_FILE.read_text(encoding="utf-8")
    except OSError:
        return CSS + LIVELY_CSS


def inject_css(scene: str | None = None) -> None:
    background = _background_data_uri(scene)
    bg_css = ""
    if background:
        # LIGHT real-weather theme (NOT black): light canvas + light overlay
        # keeps text readable over your image.
        bg_css = (
            ".stApp { background-color: #eef3f9 !important; "
            "background-image: linear-gradient(rgba(238,243,249,0.72), rgba(238,243,249,0.90)), url(\""
            + background
            + "\") !important; background-size: cover !important; background-position: center !important; "
            "background-attachment: fixed !important; background-repeat: no-repeat !important; }"
        )
    st.markdown("<style>" + _app_css() + "\n" + bg_css + "</style>", unsafe_allow_html=True)


def render_sidebar() -> dict:
    st.sidebar.title(f"🌦️ {APP_NAME}")
    st.sidebar.caption(f"Weather intelligence platform · v{APP_VERSION}")

    location_names = list(LOCATIONS.keys())
    selected_location = st.sidebar.selectbox(
        "Select location", location_names, index=0,
        help=f"{len(location_names)} locations: presets + every African location with an airport. Type to search.",
    )
    location = LOCATIONS[selected_location]

    custom_coordinates = st.sidebar.checkbox("Enter custom coordinates")
    if custom_coordinates:
        latitude = st.sidebar.number_input(
            "Latitude", min_value=-90.0, max_value=90.0,
            value=float(location["latitude"]), format="%.5f",
            help="Degrees north; valid range -90 to 90.",
        )
        longitude = st.sidebar.number_input(
            "Longitude", min_value=-180.0, max_value=180.0,
            value=float(location["longitude"]), format="%.5f",
            help="Degrees east; valid range -180 to 180.",
        )
    else:
        latitude = location["latitude"]
        longitude = location["longitude"]

    # ---------------- Real-time location ----------------
    st.sidebar.divider()
    st.sidebar.subheader("📍 Real-time location")

    geo = geolocate(key="geolocate")
    if isinstance(geo, dict) and geo.get("error"):
        st.sidebar.warning(
            f"GPS unavailable: {geo['error']}. Use the IP button below or enter coordinates."
        )
    if isinstance(geo, dict) and geo.get("latitude") is not None and not geo.get("error"):
        st.session_state["rt_location"] = (float(geo["latitude"]), float(geo["longitude"]))
        st.session_state["rt_accuracy"] = geo.get("accuracy")
        st.session_state["rt_source"] = geo.get("source", "browser_geolocation")

    if st.sidebar.button("🌐 Use my IP location (approx.)", key="use_ip_location", width="stretch"):
        result = ip_based_location()
        if result.get("status") == "success":
            st.session_state["rt_location"] = (result["latitude"], result["longitude"])
            st.session_state["rt_accuracy"] = None
            st.session_state["rt_source"] = "ip_geolocation"
            label = ", ".join(x for x in (result.get("city"), result.get("country")) if x)
            if label:
                st.session_state["rt_label"] = label
        else:
            st.sidebar.warning(result.get("reason", "Location unavailable."))

    rt_location = st.session_state.get("rt_location")
    if rt_location:
        latitude, longitude = float(rt_location[0]), float(rt_location[1])
        rt_label = st.session_state.get("rt_label")
        selected_location = rt_label or f"Real-time location ({latitude:.4f}, {longitude:.4f})"
        accuracy = st.session_state.get("rt_accuracy")
        acc_txt = f" · ±{accuracy:.0f} m" if isinstance(accuracy, (int, float)) else ""
        source = st.session_state.get("rt_source", "")
        st.sidebar.success(f"{latitude:.4f}, {longitude:.4f}{acc_txt}" + (f" · {source}" if source else ""))
        if st.sidebar.button("🧹 Clear real-time location", key="clear_rt_location", width="stretch"):
            for k in ("rt_location", "rt_accuracy", "rt_source", "rt_label"):
                st.session_state.pop(k, None)
            st.rerun()

    forecast_days = st.sidebar.slider(
        "Forecast period (days)", MIN_FORECAST_DAYS, MAX_FORECAST_DAYS, DEFAULT_FORECAST_DAYS,
    )
    rain_threshold = st.sidebar.number_input(
        "Rain-hour threshold (mm)", min_value=0.01, max_value=10.0,
        value=DEFAULT_RAIN_THRESHOLD_MM, step=0.01,
        help="An hourly timestep counts as a 'rain hour' when accumulation ≥ this.",
    )

    st.sidebar.divider()
    if st.sidebar.button("🔄 Refresh weather", width="stretch"):
        st.cache_data.clear()
        st.rerun()

    st.sidebar.caption(
        f"Weather data is retrieved from {PROVIDER_NAME}. "
        "Internet access is required for a fresh request."
    )
    st.sidebar.divider()
    st.sidebar.caption(MODEL_ESTIMATE_NOTE)

    return {
        "selected_location": selected_location,
        "latitude": float(latitude),
        "longitude": float(longitude),
        "icao": location.get("icao") if isinstance(location, dict) else None,
        "forecast_days": int(forecast_days),
        "rain_threshold": float(rain_threshold),
        "rt_source": st.session_state.get("rt_source"),
        "rt_label": st.session_state.get("rt_label"),
        "rt_accuracy": st.session_state.get("rt_accuracy"),
    }


def render_header(selected_location: str, latitude: float, longitude: float) -> None:
    st.markdown(
        f"""
        <div class="hero">
            <h1>🌍 {APP_NAME}</h1>
            <p>{APP_TAGLINE}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.caption(
        f"Selected location: {selected_location} | "
        f"Coordinates: {latitude:.4f}, {longitude:.4f}"
    )


# ====================================================================
# Current conditions
# ====================================================================
def display_current_weather(
    current: dict,
    location_name: str = "",
    hilo: tuple[float | None, float | None] | None = None,
    sunrise: str | None = None,
    sunset: str | None = None,
    provider_tz: str | None = None,
    current_time: str | None = None,
    source: str | None = None,
    accuracy: float | None = None,
) -> None:
    """Real-weather-app current-conditions hero + detail metric grid."""
    import html as _html

    temperature = safe_float(current.get("temperature_2m"))
    humidity = safe_float(current.get("relative_humidity_2m"))
    dew_point = safe_float(current.get("dew_point_2m"))
    wind = safe_float(current.get("wind_speed_10m"))
    direction = safe_float(current.get("wind_direction_10m"))
    gusts = safe_float(current.get("wind_gusts_10m"))
    pressure = safe_float(current.get("surface_pressure"))
    pressure_msl = safe_float(current.get("pressure_msl"))
    cloud = safe_float(current.get("cloud_cover"))
    precipitation = safe_float(current.get("precipitation"))
    apparent = safe_float(current.get("apparent_temperature"))
    visibility = safe_float(current.get("visibility"))
    uv_index = safe_float(current.get("uv_index"))
    snowfall = safe_float(current.get("snowfall"))
    is_day = current.get("is_day")
    code = current.get("weather_code")

    icon = weather_icon(code)
    condition = describe_weather_code(code)
    temp_txt = _fmt(temperature, 1)
    apparent_txt = _fmt(apparent, 1)

    hi_txt, lo_txt = (None, None)
    if hilo:
        hi_txt = _fmt(hilo[0], 0) if hilo[0] is not None else None
        lo_txt = _fmt(hilo[1], 0) if hilo[1] is not None else None
    hilo_html = ""
    if hi_txt or lo_txt:
        hilo_html = f'<span class="wx-hilo">H {hi_txt or "–"}° · L {lo_txt or "–"}°</span>'

    loc_html = _html.escape(location_name) if location_name else "Current location"
    when = current_time or current.get("time") or ""
    tz_html = _html.escape(provider_tz or "")
    night = " · night" if is_day == 0 else (" · day" if is_day == 1 else "")

    hero = f"""
    <div class="wx-hero">
      <div class="wx-loc">📍 {loc_html}</div>
      <div class="wx-time">{_html.escape(str(when))} {tz_html}{night} · model estimate</div>
      <div class="wx-temp-row">
        <div class="wx-icon">{icon}</div>
        <div>
          <div class="wx-temp">{temp_txt}°</div>
          <div class="wx-cond">{_html.escape(condition)}</div>
          <div class="wx-feels">Feels like {apparent_txt}° {hilo_html}</div>
        </div>
      </div>
      <div class="wx-chips">
        <span class="wx-chip">💧 {_fmt(humidity, 0)}% humidity</span>
        <span class="wx-chip">🌡️ Dew point {_fmt(dew_point, 1)}°</span>
        <span class="wx-chip">💨 {_fmt(wind, 1)} km/h {cardinal_direction(direction)}</span>
        <span class="wx-chip">🌬️ Gusts {_fmt(gusts, 1)} km/h</span>
        <span class="wx-chip">🧭 {_fmt(direction, 0)}° FROM</span>
        <span class="wx-chip">☁️ Cloud {_fmt(cloud, 0)}%</span>
        <span class="wx-chip">📊 {_fmt(pressure_msl, 0)} hPa (MSL)</span>
        <span class="wx-chip">🌧️ {_fmt(precipitation, 1)} mm</span>
        <span class="wx-chip">☀️ UV {_fmt(uv_index, 1)}</span>
        <span class="wx-chip">👁️ {_fmt((visibility or 0)/1000.0 if visibility is not None else None, 1)} km vis</span>
        <span class="wx-chip">🌅 {sunrise or '–'} · 🌇 {sunset or '–'}</span>
      </div>
    </div>
    """
    st.markdown(hero, unsafe_allow_html=True)

    if source:
        accuracy_txt = f" · GPS accuracy ±{accuracy:.0f} m" if isinstance(accuracy, (int, float)) else ""
        st.caption(
            f"📍 Real-time source: **{source}**{accuracy_txt} — showing the weather for **{location_name}**. "
            "Current conditions are Open-Meteo **model estimates** for those exact coordinates."
        )

    # detailed metric grid
    metrics = [
        ("Air temperature", _fmt(temperature, 1), "°C"),
        ("Feels like", apparent_txt, "°C"),
        ("Relative humidity", _fmt(humidity, 0), "%"),
        ("Dew point", _fmt(dew_point, 1), "°C"),
        ("Wind", _fmt(wind, 1), f"km/h {cardinal_direction(direction)}"),
        ("Wind gusts", _fmt(gusts, 1), "km/h"),
        ("Wind direction", _fmt(direction, 0), f"° FROM {cardinal_direction(direction)}"),
        ("Cloud cover", _fmt(cloud, 0), "%"),
        ("Surface pressure", _fmt(pressure, 0), "hPa"),
        ("Sea-level pressure", _fmt(pressure_msl, 0), "hPa"),
        ("Precipitation", _fmt(precipitation, 1), "mm"),
        ("Snowfall", _fmt(snowfall, 1), "cm"),
        ("UV index", _fmt(uv_index, 1), ""),
        ("Visibility", _fmt((visibility or 0)/1000.0 if visibility is not None else None, 1), "km"),
        ("Sunrise", sunrise or "–", ""),
        ("Sunset", sunset or "–", ""),
    ]
    cells = "".join(
        f'<div class="wx-metric"><div class="k">{_html.escape(k)}</div>'
        f'<div class="v">{_html.escape(str(v))}</div>'
        f'<div class="s">{_html.escape(str(s))}</div></div>'
        for k, v, s in metrics
    )
    st.markdown(f'<div class="wx-metric-grid">{cells}</div>', unsafe_allow_html=True)
    st.caption(PROVIDER_CAPTION + " · 1 knot = 1.852 km/h · wind direction is where it blows FROM.")


# ====================================================================
# Tabs
# ====================================================================
def render_hourly_strip(hourly: pd.DataFrame, hours: int = 24) -> None:
    """Real-weather-app hourly forecast strip."""
    import html as _html

    if hourly is None or hourly.empty:
        st.info("No hourly data.")
        return
    st.subheader("Hourly forecast")
    cells = []
    window = hourly.head(hours)
    for _, row in window.iterrows():
        t = row.get("time")
        if hasattr(t, "strftime"):
            time_label = t.strftime("%H:%M")
        else:
            time_label = str(t)[-5:] if t else ""
        temp = safe_float(row.get("temperature_2m"))
        pop = safe_float(row.get("precipitation_probability"))
        icon = weather_icon(row.get("weather_code"))
        cells.append(
            f'<div class="wx-hour"><div class="t">{_html.escape(time_label)}</div>'
            f'<div class="i">{icon}</div>'
            f'<div class="v">{_fmt(temp, 0)}°</div>'
            f'<div class="p">💧 {_fmt(pop, 0)}%</div></div>'
        )
    st.markdown('<div class="wx-hourly">' + "".join(cells) + "</div>", unsafe_allow_html=True)


def render_daily_forecast(daily_frame: pd.DataFrame, days: int = 16) -> None:
    """Real-weather-app daily forecast list."""
    import html as _html

    if daily_frame is None or daily_frame.empty:
        st.info("No daily forecast.")
        return
    st.subheader("Daily forecast")
    frame = daily_frame.head(days)
    today = datetime.now().date()
    rows_html = []
    for _, row in frame.iterrows():
        date_raw = row.get("date")
        try:
            d = pd.to_datetime(date_raw).date()
        except Exception:
            d = None
        if d is None:
            name = str(date_raw)
        elif d == today:
            name = "Today"
        elif d.toordinal() == today.toordinal() + 1:
            name = "Tomorrow"
        else:
            name = d.strftime("%a, %d %b")
        hi = safe_float(row.get("temperature_2m_max"))
        lo = safe_float(row.get("temperature_2m_min"))
        pop = safe_float(row.get("precipitation_probability_max"))
        rain = safe_float(row.get("precipitation_sum"))
        icon = weather_icon(row.get("weather_code"))
        rows_html.append(
            f'<div class="wx-day"><span class="name">{_html.escape(name)}</span>'
            f'<span class="icon">{icon}</span>'
            f'<span class="pop">💧 {_fmt(pop, 0)}%</span>'
            f'<span class="muted" style="min-width:52px;text-align:right;">{_fmt(rain, 1)} mm</span>'
            f'<span class="rng">{_fmt(hi, 0)}° <span class="lo">{_fmt(lo, 0)}°</span></span></div>'
        )
    st.markdown("".join(rows_html), unsafe_allow_html=True)


def _render_vibes(scene: str, current: dict, rain_analysis: dict, hourly: pd.DataFrame) -> None:
    """Umbrella verdict + truthful sarcastic remark."""
    from .vibes import sarcastic_remark, umbrella_advice

    umbrella = umbrella_advice(current, rain_analysis, hourly)
    remark = sarcastic_remark(scene, current, rain_analysis, hourly)

    st.subheader("☔ Umbrella? + a sarcastic word from the forecast")
    if umbrella["bring_umbrella"]:
        st.warning(f"**{umbrella['title']}** — {umbrella['detail']}")
    else:
        st.success(f"**{umbrella['title']}** — {umbrella['detail']}")
    st.info(remark)
    st.caption(
        "Sarcasm adds tone, **not facts**. Umbrella advice reflects current + short-term "
        "model data; verify locally. This is a prototype, not a guarantee."
    )


def _render_crop_gantt(stages: list[dict], total_days: int) -> None:
    """Render a light, readable crop-stage timeline."""
    total = max(1, int(total_days))
    rows = []
    for stage in stages:
        left = 100.0 * stage["start_day"] / total
        width = max(1.5, 100.0 * (stage["end_day"] - stage["start_day"]) / total)
        rows.append(
            '<div class="agro-stage">'
            f'<div class="agro-stage-name">{html.escape(str(stage["stage"]))}</div>'
            '<div class="agro-track">'
            f'<div class="agro-bar" style="left:{left:.2f}%;width:{width:.2f}%"></div>'
            '</div>'
            f'<div class="agro-stage-date">{stage["start"]:%d %b} – {stage["end"]:%d %b}</div>'
            '</div>'
        )
    st.markdown('<div class="agro-gantt">' + "".join(rows) + "</div>", unsafe_allow_html=True)


def _spray_windows(
    hourly: pd.DataFrame,
    rain_threshold: float,
    sensitivity: str,
) -> pd.DataFrame:
    """Per-day spray suitability from the hourly forecast (rule-based)."""
    if hourly is None or hourly.empty or "time" not in hourly.columns:
        return pd.DataFrame()

    frame = hourly.head(72).copy().reset_index(drop=True)
    frame["time"] = pd.to_datetime(frame["time"], errors="coerce")
    frame = frame.dropna(subset=["time"])
    if frame.empty:
        return pd.DataFrame()

    frame["date"] = frame["time"].dt.date
    precip = pd.to_numeric(frame.get("precipitation"), errors="coerce").fillna(0)
    rh = pd.to_numeric(frame.get("relative_humidity_2m"), errors="coerce")
    temp = pd.to_numeric(frame.get("temperature_2m"), errors="coerce")

    threshold = max(float(rain_threshold), 0.01)
    frame["dry"] = precip < threshold
    frame["humid_hour"] = (rh >= 85) & temp.between(12, 32)

    risk_limits = {"Low": 12, "Medium": 8, "High": 5}
    limit = risk_limits.get(sensitivity, 8)

    rows = []
    for day, group in frame.groupby("date"):
        dry_hours = int(group["dry"].sum())
        wet_hours = int(len(group) - dry_hours)
        rain_mm = float(precip.loc[group.index].sum())
        humid_hours = int(group["humid_hour"].fillna(False).sum())

        best_len = 0
        best_start = best_end = None
        run_start = None
        for stamp, is_dry in zip(group["time"], group["dry"]):
            if is_dry and run_start is None:
                run_start = stamp
            elif not is_dry and run_start is not None:
                length = (stamp - run_start).total_seconds() / 3600.0
                if length > best_len:
                    best_len, best_start, best_end = length, run_start, stamp
                run_start = None
        if run_start is not None:
            last = group["time"].iloc[-1] + pd.Timedelta(hours=1)
            length = (last - run_start).total_seconds() / 3600.0
            if length > best_len:
                best_len, best_start, best_end = length, run_start, last

        risk = "High" if humid_hours >= limit else (
            "Moderate" if humid_hours >= limit * 0.6 else "Low"
        )
        if rain_mm >= 10:
            risk = "High"

        rows.append({
            "Date": day.strftime("%a %d %b"),
            "Dry hours": dry_hours,
            "Wet hours": wet_hours,
            "Rain (mm)": round(rain_mm, 1),
            "Longest dry run (h)": int(best_len),
            "Best spray window": (
                f"{best_start:%H:%M}–{best_end:%H:%M}" if best_len >= 2 else "No suitable window"
            ),
            "Disease risk": risk,
        })
    return pd.DataFrame(rows)


def render_farmer_tab(
    weather: dict,
    current: dict,
    hourly: pd.DataFrame,
    daily_frame: pd.DataFrame,
    rain_analysis: dict,
    daily_rain: pd.DataFrame,
    selected_location: str,
    latitude: float,
    longitude: float,
    rain_threshold: float = 0.1,
    hybrid: dict | None = None,
) -> None:
    st.header("🌱 Farmer Workspace — field-level agrometeorology")
    st.write(
        "Precise-location agrometeorology: what can be planted now, an indicative "
        "crop calendar, field water balance, soil-test handling and a 14-day field timeline."
    )
    st.caption(
        "Indicative agronomic guidance from **model data**, not a field prescription. "
        "Planting windows and crop thresholds are generic — confirm with your local extension service."
    )

    # ------------------------------------------------------------------
    # 1. Precise field location
    # ------------------------------------------------------------------
    with st.expander("📍 Field & precise location", expanded=True):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.metric("Latitude", f"{latitude:.5f}°")
        with c2:
            st.metric("Longitude", f"{longitude:.5f}°")
        with c3:
            elevation = safe_float(weather.get("elevation_m"))
            st.metric("Model elevation", "Unavailable" if elevation is None else f"{elevation:.0f} m")
        with c4:
            accuracy = st.session_state.get("rt_accuracy")
            st.metric("GPS accuracy", "—" if not isinstance(accuracy, (int, float)) else f"±{accuracy:.0f} m")

        source = st.session_state.get("rt_source")
        st.caption(
            f"Location source: **{source or 'manual / preset'}** · selected: {selected_location}"
        )
        grid_lat = weather.get("latitude")
        grid_lon = weather.get("longitude")
        if grid_lat is not None and grid_lon is not None:
            st.caption(
                f"Provider model grid point: {float(grid_lat):.4f}, {float(grid_lon):.4f}. "
                "A field can be wetter, drier, warmer or cooler than the grid average."
            )
        st.info(
            "For **field precision**, use **📍 Real-time location** in the sidebar (browser GPS), "
            "or enter the field coordinates under *custom coordinates*. The accuracy above is the "
            "browser's estimate; the weather model grid is far coarser than a field."
        )
        if st.button("📍 Use my precise GPS for this field", key="farmer_gps_btn"):
            st.session_state["farmer_gps"] = True
        if st.session_state.get("farmer_gps"):
            farmer_geo = geolocate(key="farmer_geolocate")
            if isinstance(farmer_geo, dict):
                if farmer_geo.get("error"):
                    st.warning(f"GPS unavailable: {farmer_geo['error']}")
                    st.session_state["farmer_gps"] = False
                elif farmer_geo.get("latitude") is not None:
                    st.session_state["rt_location"] = (
                        float(farmer_geo["latitude"]), float(farmer_geo["longitude"])
                    )
                    st.session_state["rt_accuracy"] = farmer_geo.get("accuracy")
                    st.session_state["rt_source"] = farmer_geo.get("source", "browser_geolocation")
                    st.session_state["farmer_gps"] = False
                    st.rerun()
        st.session_state.setdefault("field_name", "My field")
        st.session_state.setdefault("field_area_ha", 1.0)
        fc1, fc2 = st.columns(2)
        with fc1:
            field_name = st.text_input("Field / plot name", key="field_name")
        with fc2:
            area_ha = st.number_input(
                "Field area (ha)", min_value=0.01, max_value=100000.0,
                step=0.1, key="field_area_ha",
            )
        st.caption(f"Working on **{field_name}** · {area_ha:.2f} ha.")

    zone = climate_zone(latitude)
    st.caption(
        f"Climate zone used for planting windows: **{ZONE_LABELS[zone]}**. "
        "This is a broad latitude band; elevation and local microclimate are not fully captured."
    )

    # Recent NASA POWER context (cached; satellite/reanalysis, not a station).
    nasa_result = cached_nasa_power(latitude, longitude, 10)
    nasa_frame = (
        nasa_power_daily_frame(nasa_result)
        if nasa_result.get("status") == "success"
        else pd.DataFrame()
    )

    # ------------------------------------------------------------------
    # 2. Soil profile: farmer's lab test or available model data
    # ------------------------------------------------------------------
    st.subheader("🧪 Soil profile")
    soil_mode = st.radio(
        "How should we assess the soil?",
        ["Use available data (no lab test)", "I have a soil test"],
        horizontal=True, key="soil_mode",
    )
    if soil_mode == "I have a soil test":
        st.caption(
            "The values below start as placeholders — replace each one with your lab report. "
            "The app uses exactly what is shown; modelled soil moisture/temperature are kept alongside."
        )
        c1, c2, c3 = st.columns(3)
        ph = c1.number_input("pH (water)", 0.0, 14.0, 6.5, 0.1, key="soil_ph")
        organic = c2.number_input("Organic matter (%)", 0.0, 30.0, 1.5, 0.1, key="soil_om")
        depth = c3.number_input("Sample depth (cm)", 0.0, 120.0, 20.0, 5.0, key="soil_depth")
        c4, c5, c6 = st.columns(3)
        nitrogen = c4.number_input("Nitrogen N (mg/kg)", 0.0, 1000.0, 10.0, 1.0, key="soil_n")
        phosphorus = c5.number_input("Phosphorus P (mg/kg)", 0.0, 1000.0, 8.0, 1.0, key="soil_p")
        potassium = c6.number_input("Potassium K (mg/kg)", 0.0, 2000.0, 80.0, 1.0, key="soil_k")
        texture = st.selectbox("Texture class", TEXTURES, index=TEXTURES.index("Unknown"), key="soil_texture")
        measured = normalise_soil_test(
            ph=ph, organic_matter_pct=organic, nitrogen_mg_kg=nitrogen,
            phosphorus_mg_kg=phosphorus, potassium_mg_kg=potassium,
            texture=texture, depth_cm=depth,
        )
        # Keep the modelled soil-water context, but let the lab test override chemistry.
        soil = {**soil_auto_profile(current, hourly, nasa_frame), **measured}
        soil["measured"] = True
        soil["source"] = "farmer_soil_test_plus_model_water"
        soil["missing"] = []
        for warning in measured["warnings"]:
            st.warning(warning)
        st.success("Using your soil test to refine crop suitability.")
    else:
        soil = soil_auto_profile(current, hourly, nasa_frame)
        st.info(
            "No lab test entered. This assessment uses **modelled soil moisture/temperature**, "
            "**forecast rainfall** and **NASA POWER wetness**. pH, N, P, K, organic matter and "
            "texture are **not measured by weather models**, so they stay blank — they are not invented."
        )

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        display_metric("Soil pH", None if soil.get("ph") is None else f"{soil['ph']:.1f}")
    with c2:
        display_metric(
            "Organic matter",
            None if soil.get("organic_matter_pct") is None else f"{soil['organic_matter_pct']:.1f}",
            " %",
        )
    with c3:
        value = soil.get("nitrogen_mg_kg")
        display_metric("Nitrogen (N)", None if value is None else f"{value:.0f}", " mg/kg")
    with c4:
        value = soil.get("phosphorus_mg_kg")
        display_metric("Phosphorus (P)", None if value is None else f"{value:.0f}", " mg/kg")

    c5, c6, c7, c8 = st.columns(4)
    with c5:
        value = soil.get("potassium_mg_kg")
        display_metric("Potassium (K)", None if value is None else f"{value:.0f}", " mg/kg")
    with c6:
        display_metric("Texture", soil.get("texture") or "Not tested")
    with c7:
        value = soil.get("soil_moisture_0_7")
        display_metric("Modelled soil moisture (0–7 cm)", None if value is None else f"{value:.3f}", " m³/m³")
    with c8:
        value = soil.get("soil_temperature_0cm")
        display_metric("Modelled soil temperature", None if value is None else f"{value:.1f}", " °C")

    if not soil.get("measured") and soil.get("root_zone_wetness") is not None:
        st.caption(
            f"NASA POWER root-zone wetness (recent mean): {soil['root_zone_wetness']:.3f} "
            "(fraction, not a volumetric sensor reading)."
        )

    # ------------------------------------------------------------------
    # 3. What can be planted now?
    # ------------------------------------------------------------------
    st.subheader("🌱 What can you plant now?")
    month = datetime.now().month
    if current.get("time"):
        try:
            month = datetime.fromisoformat(str(current.get("time"))).month
        except ValueError:
            pass
    temperature = safe_float(current.get("temperature_2m"))
    soil_moisture = soil.get("soil_moisture_0_7")
    if soil_moisture is None:
        soil_moisture = safe_float(current.get("soil_moisture_0_to_7cm"))
    rain_7 = None
    if daily_frame is not None and not daily_frame.empty and "precipitation_sum" in daily_frame.columns:
        rain_7 = float(pd.to_numeric(daily_frame["precipitation_sum"].head(7), errors="coerce").sum())

    ranked = rank_crops(
        latitude=latitude, month=month, temperature_c=temperature,
        soil_moisture=soil_moisture, rain_next_7_mm=rain_7, ph=soil.get("ph"),
    )
    st.caption(
        f"Scored for **{MONTH_NAMES[month - 1]}**, **{ZONE_LABELS[zone]}**, "
        f"air temperature {'—' if temperature is None else f'{temperature:.1f} °C'}, "
        f"modelled soil moisture {'—' if soil_moisture is None else f'{soil_moisture:.3f} m³/m³'}, "
        f"7-day rain {'—' if rain_7 is None else f'{rain_7:.0f} mm'}."
    )
    crop_rows = [
        {
            "Crop": f"{item['emoji']} {item['name']}",
            "Match (0–100)": item["score"],
            "Verdict": item["label"],
            "Cycle": "Perennial" if item["perennial"] else "Annual",
            "Indicative planting window": item["planting_window"],
            "Days to maturity": item["days_to_maturity"],
            "Season water (mm)": int(round(item["water_need_mm"])),
            "Drought tolerance": item["drought"],
        }
        for item in ranked[:12]
    ]
    st.dataframe(pd.DataFrame(crop_rows), width="stretch", hide_index=True)
    st.bar_chart(
        pd.DataFrame(
            [{"Crop": item["name"], "Match score": item["score"]} for item in ranked[:12]]
        ).set_index("Crop"),
        y_label="Match score (0–100)",
    )
    st.caption(
        "Score components: 35 planting window · 30 temperature · 20 soil water/rain · "
        "15 pH (a neutral 7.5 credit is used when pH is untested). "
        "Perennials are long-cycle; their 'planting window' is indicative only."
    )

    # ------------------------------------------------------------------
    # 4. Crop calendar for the chosen crop
    # ------------------------------------------------------------------
    st.subheader("🌾 Crop calendar & planting decision")
    labels = [f"{item['emoji']} {item['name']}" for item in ranked]
    if st.session_state.get("crop_choice") not in labels:
        st.session_state["crop_choice"] = labels[0]
    choice = st.selectbox("Choose a crop to inspect", labels, key="crop_choice")
    result = ranked[labels.index(choice)]
    crop = result["crop"]

    d1, d2, d3, d4 = st.columns(4)
    with d1:
        st.metric("Match score", f"{result['score']:.0f}/100", result["label"])
    with d2:
        st.metric("Days to maturity", f"{result['days_to_maturity']} days")
    with d3:
        st.metric("Season water need", f"{result['water_need_mm']:.0f} mm")
    with d4:
        st.metric("Ideal pH", result["ph_range"])

    for reason in result["reasons"]:
        st.success(reason)
    for warning in result["warnings"]:
        st.warning(warning)
    st.caption(
        f"Indicative planting window: {result['planting_window']} · "
        f"drought tolerance: {result['drought']} · {result['note']}"
    )

    pc1, pc2 = st.columns(2)
    with pc1:
        planting_date = st.date_input("Planned planting date", value=date.today(), key="planting_date")
    with pc2:
        maturity_days = st.number_input(
            "Days to maturity (adjust for variety)", min_value=30, max_value=600,
            value=int(result["days_to_maturity"]), step=5, key="maturity_days",
        )
    stages = crop_timeline(crop, planting_date, int(maturity_days))
    _render_crop_gantt(stages, int(maturity_days))
    st.dataframe(
        pd.DataFrame([
            {
                "Stage": stage["stage"],
                "Start": stage["start"].strftime("%d %b %Y"),
                "End": stage["end"].strftime("%d %b %Y"),
                "Duration (days)": stage["duration_days"],
            }
            for stage in stages
        ]),
        width="stretch", hide_index=True,
    )

    gdd = gdd_summary(
        daily_frame, hourly, base_c=crop.gdd_base_c,
        maturity_gdd=crop.gdd_maturity,
    )
    if gdd["total"] is not None:
        estimate = gdd.get("estimated_days_to_maturity")
        st.caption(
            f"Forecast thermal time: **{gdd['total']:.0f} GDD** (base {crop.gdd_base_c:.0f} °C) "
            f"over {gdd['days']} days · ≈{gdd['mean_daily']:.1f} GDD/day. "
            + (f"At this rate, ~{estimate} days to maturity " if estimate else "")
            + f"(crop reference {crop.gdd_maturity:.0f} GDD). Model estimate, not a field measurement."
        )
    if rain_7 is not None and result["water_need_mm"]:
        st.caption(
            f"7-day forecast rain is {rain_7:.0f} mm — about "
            f"{100.0 * rain_7 / result['water_need_mm']:.0f}% of the crop's indicative "
            f"**seasonal** water need ({result['water_need_mm']:.0f} mm). "
            "A 7-day total is not a seasonal target."
        )

    # ------------------------------------------------------------------
    # 5. Agrometeorological indicators
    # ------------------------------------------------------------------
    st.subheader("📊 Agrometeorological indicators")
    indicators = agro_indicators(current, hourly, daily_frame, daily_rain)

    i1, i2, i3, i4 = st.columns(4)
    with i1:
        display_metric("Reference ET₀ today", _fmt(indicators["et0_today_mm"], 2), " mm/day",
                       help="FAO-56 reference evapotranspiration from the provider (model).")
    with i2:
        display_metric("Rain next 7 days", _fmt(indicators["rain_7d_mm"], 1), " mm")
    with i3:
        display_metric("Water balance next 7 days", _fmt(indicators["balance_7d_mm"], 1), " mm",
                       help="Rain − ET₀. A water-balance indicator, not a soil-water measurement.")
    with i4:
        aridity = indicators["aridity_index"]
        display_metric(
            "Aridity (rain / ET₀)",
            None if aridity is None else f"{aridity:.2f}",
            "",
            help=f"Simple ratio; {indicators['aridity_label']} in this forecast period.",
        )

    i5, i6, i7, i8 = st.columns(4)
    with i5:
        display_metric("Growing degree days (base 10 °C)", _fmt(indicators["gdd_10c_total"], 0), " GDD")
    with i6:
        display_metric("Heat-stress hours (≥35 °C)", indicators["heat_stress_hours"], " h")
    with i7:
        display_metric("Leaf-wetness proxy", indicators["leaf_wetness_hours"], " h",
                       help="Hours with RH ≥ 90 % or T−T_d ≤ 1 °C; an approximation, not a leaf sensor.")
    with i8:
        display_metric("Longest dry spell", indicators["dry_spell_days"], " days",
                       help="Consecutive forecast days below 1 mm rainfall.")

    i9, i10, i11, i12 = st.columns(4)
    with i9:
        display_metric("Soil moisture (0–7 cm)", _fmt(indicators["soil_moisture"], 3), " m³/m³")
    with i10:
        display_metric("Soil temperature", _fmt(indicators["soil_temperature"], 1), " °C")
    with i11:
        display_metric("Shortwave radiation", _fmt(indicators["shortwave_radiation"], 0), " W/m²")
    with i12:
        display_metric("Vapour pressure deficit", _fmt(indicators["vpd_kpa"], 2), " kPa")

    balance = indicators.get("water_balance")
    if balance is not None and not balance.empty:
        chart_columns = [c for c in ("rain_mm", "et0_mm") if c in balance.columns]
        if chart_columns:
            st.markdown("**Daily water balance**")
            st.bar_chart(balance.set_index("date")[chart_columns], y_label="mm/day")
            st.caption(
                "Rainfall vs FAO-56 reference ET₀. This is an atmospheric water-balance "
                "indicator; it is not a measurement of root-zone soil water."
            )
    gdd_series = indicators.get("gdd_series")
    if gdd_series is not None and not gdd_series.empty:
        st.markdown("**Growing degree days (base 10 °C)**")
        st.line_chart(gdd_series.set_index("date")["gdd"], y_label="GDD/day")

    # ------------------------------------------------------------------
    # 6. What-If simulator: spray windows & disease risk
    # ------------------------------------------------------------------
    st.subheader("🎛️ What-If: spray windows & disease risk")
    st.caption(
        "Change the rain-hour threshold and crop sensitivity to see how the spray window and "
        "fungal-risk outlook shift. This is a transparent rule-based simulator, not a new forecast."
    )
    w1, w2 = st.columns([2, 1])
    with w1:
        whatif_threshold = st.slider(
            "Rain-hour threshold for spraying (mm/h)",
            0.0, 5.0, float(rain_threshold), 0.1, key="whatif_spray_threshold",
            help="Hours at or above this rainfall rate are treated as unsuitable for spraying.",
        )
    with w2:
        sensitivity = st.select_slider(
            "Crop disease sensitivity", ["Low", "Medium", "High"],
            value="Medium", key="whatif_sensitivity",
        )

    badges = fx_narrator.agri_badges(
        indicators.get("vpd_kpa"),
        safe_float(current.get("relative_humidity_2m")),
        indicators.get("leaf_wetness_hours"),
        indicators.get("soil_moisture"),
    )
    if badges:
        st.markdown(
            "".join(
                _pill(f"{badge['badge']} — {badge['detail']}", badge["level"])
                for badge in badges
            ),
            unsafe_allow_html=True,
        )

    spray = _spray_windows(hourly, whatif_threshold, sensitivity)
    if spray.empty:
        st.info("Spray-window analysis is unavailable for this forecast.")
    else:
        st.dataframe(spray, width="stretch", hide_index=True)
        st.caption(
            "Spray suitability is a weather-window indicator only: always follow the label, "
            "wind direction, bee-safety and pre-harvest interval rules for your product."
        )

    # ------------------------------------------------------------------
    # 7. 14-day field timeline
    # ------------------------------------------------------------------
    st.subheader("🗓️ 14-day field timeline")
    timeline = field_timeline(hourly, daily_frame, days=14)
    if timeline.empty:
        st.info("Field timeline unavailable for this forecast.")
    else:
        display = timeline.rename(columns={
            "date": "Date",
            "rain_mm": "Rain (mm)",
            "et0_mm": "ET₀ (mm)",
            "water_balance_mm": "Rain − ET₀ (mm)",
            "cumulative_balance_mm": "Cumulative balance (mm)",
            "soil_moisture": "Soil moisture (m³/m³)",
            "soil_temperature": "Soil temp (°C)",
            "gdd": "GDD/day",
            "gdd_cumulative": "GDD cumulative",
            "temperature_2m_max": "T max (°C)",
            "temperature_2m_min": "T min (°C)",
            "precipitation_probability_max": "Rain probability (%)",
            "wind_speed_10m_max": "Max wind (km/h)",
            "field_flag": "Field flag",
        })
        st.dataframe(display, width="stretch", hide_index=True)
        st.download_button(
            "Download 14-day field timeline CSV",
            data=display.to_csv(index=False).encode("utf-8"),
            file_name="ophion_meteo_field_timeline.csv",
            mime="text/csv",
        )

    # ------------------------------------------------------------------
    # 7. Advisories
    # ------------------------------------------------------------------
    st.subheader("🚜 Field advisories")
    for advisory in generate_farmer_advisory(current, rain_analysis):
        st.info(advisory)
    st.info(irrigation_advice(indicators["balance_7d_mm"], indicators["soil_moisture"]))
    st.warning(
        "Atmospheric relative humidity is not soil moisture. Irrigation decisions require actual "
        "field conditions, crop type, growth stage, soil characteristics and water availability."
    )

    st.subheader("🌧️ Rainfall outlook")
    if not daily_rain.empty and "rainfall_mm" in daily_rain.columns:
        st.bar_chart(daily_rain.set_index("date")["rainfall_mm"], y_label="Rainfall (mm)")

    with st.expander("🛰️ Recent NASA POWER context (satellite/reanalysis)"):
        if nasa_frame.empty:
            st.caption(
                "NASA POWER is unavailable right now. "
                + str(nasa_result.get("reason", "No data returned."))
            )
        else:
            st.dataframe(nasa_frame.tail(10), width="stretch", hide_index=True)
            st.caption(
                "NASA POWER is satellite/reanalysis, not a station observation. "
                "GWETROOT/GWETTOP are wetness fractions, not volumetric soil moisture."
            )


# --------------------------------------------------------------------
# Dual-layer helpers: OPHION hybrid banner + plain-English cards
# --------------------------------------------------------------------
def _pill(text: str, level: str = "info") -> str:
    return f'<span class="oph-pill oph-{level}">{html.escape(str(text))}</span>'


def _nearest_row(frame: pd.DataFrame, when: Any) -> pd.Series | None:
    if frame is None or frame.empty or "time" not in frame.columns:
        return None
    stamps = pd.to_datetime(frame["time"], errors="coerce")
    target = pd.to_datetime(when, errors="coerce")
    if pd.isna(target) or stamps.dropna().empty:
        return frame.iloc[0]
    try:
        return frame.loc[(stamps - target).abs().idxmin()]
    except (ValueError, TypeError):
        return frame.iloc[0]


def render_hybrid_banner(hybrid: dict | None) -> None:
    """Compact provenance + skill banner for the OPHION corrected forecast."""
    if not hybrid or hybrid.get("status") != "success":
        st.info(
            "OPHION hybrid correction is unavailable right now — the app is showing the "
            "raw provider forecast. Nothing has been substituted."
        )
        return

    provenance = hybrid.get("provenance", {})
    agreement = (hybrid.get("ensemble") or {}).get("agreement", {})
    frame = hybrid.get("hybrid")
    row = _nearest_row(frame, datetime.now())
    raw = safe_float(row.get("temperature_2m_raw")) if row is not None else None
    corrected = safe_float(row.get("temperature_2m")) if row is not None else None
    delta = None if raw is None or corrected is None else corrected - raw

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric(
            "OPHION corrected now",
            "Unavailable" if corrected is None else f"{corrected:.1f} °C",
            None if delta is None else f"{delta:+.1f} °C vs raw model",
        )
    with c2:
        st.metric(
            "Raw ensemble now",
            "Unavailable" if raw is None else f"{raw:.1f} °C",
        )
    with c3:
        station = provenance.get("station")
        st.metric("Nearest live station", station or "Not in range")
    with c4:
        spread = agreement.get("temperature_spread_mean_c")
        st.metric(
            "Model spread (mean)",
            "—" if spread is None else f"{spread:.1f} °C",
            f"{agreement.get('n_models', 0)} models",
        )

    st.markdown(
        _pill(f"Provenance: {provenance.get('badge', 'Unknown')}", "info")
        + "".join(_pill(layer, "soft") for layer in provenance.get("layers", [])),
        unsafe_allow_html=True,
    )
    st.caption(fx_narrator.model_agreement_text(agreement))

    scoreboard = hybrid.get("scoreboard") or {}
    if scoreboard.get("status") == "ok":
        raw_stats = scoreboard.get("raw") or {}
        corr_stats = scoreboard.get("corrected") or {}
        st.caption(
            f"Live verification on {scoreboard.get('n', 0)} matched hour(s): "
            f"raw MAE {raw_stats.get('mae')} °C → OPHION MAE {corr_stats.get('mae')} °C "
            f"(RMSE {corr_stats.get('rmse')} °C)."
        )


def render_metric_pills(current: dict, hourly: pd.DataFrame) -> None:
    """Plain-English status pills next to the technical numbers."""
    dew = safe_float(current.get("dew_point_2m"))
    rh = safe_float(current.get("relative_humidity_2m"))
    vpd = safe_float(current.get("vapour_pressure_deficit"))
    wind = safe_float(current.get("wind_speed_10m"))
    direction = safe_float(current.get("wind_direction_10m"))

    comfort = fx_narrator.dew_point_comfort(dew, rh)
    tendency = fx_narrator.pressure_tendency(hourly)

    pills = [
        _pill(f"{comfort['emoji']} {comfort['label']}", comfort["level"]),
    ]
    if vpd is not None:
        level = "good" if 0.8 <= vpd <= 2.0 else ("warn" if vpd > 2.0 else "info")
        pills.append(_pill(f"VPD {vpd:.1f} kPa", level))
    if wind is not None:
        pills.append(_pill(
            f"Wind {wind:.0f} km/h from {cardinal_direction(direction)}", "info"
        ))
    if tendency["delta_3h_hpa"] is not None:
        pills.append(_pill(
            f"Pressure {tendency['label']} ({tendency['delta_3h_hpa']:+.1f} hPa/3h)", "info"
        ))
    st.markdown("".join(pills), unsafe_allow_html=True)
    st.caption(comfort["detail"])


def render_best_windows_card(hourly: pd.DataFrame, rain_threshold: float) -> None:
    """Best 3-hour windows for outdoor time, drying/errands and travel."""
    windows = fx_narrator.best_windows(hourly, rain_threshold)
    if windows.get("status") != "success":
        return

    st.subheader("⏰ Best window today")
    cols = st.columns(3)
    specs = [
        ("outdoor", "🌤️ Outdoor / exercise", "Comfortable temperature, low rain risk and manageable wind."),
        ("drying", "🧺 Drying & errands", "Low humidity, sunshine and a breeze — best for laundry and errands."),
        ("travel", "🚗 Travel", "Best visibility and least rain for a journey."),
    ]
    for column, (key, label, detail) in zip(cols, specs):
        window = windows.get(key)
        with column:
            if not window:
                st.info(f"{label}: no clear window in the next 48 h.")
                continue
            start = pd.Timestamp(window["start"]).strftime("%a %H:%M")
            end = pd.Timestamp(window["end"]).strftime("%H:%M")
            st.markdown(
                f"<div class='best-window'><div class='bw-label'>{label}</div>"
                f"<div class='bw-time'>{start} – {end}</div>"
                f"<div class='bw-detail'>{detail}</div></div>",
                unsafe_allow_html=True,
            )


def render_weather_story_card(
    current: dict, hourly: pd.DataFrame, convective: pd.DataFrame | None
) -> None:
    st.subheader("🧭 Why is this happening?")
    story = fx_narrator.weather_story(current, hourly, convective)
    st.markdown(f"<div class='weather-story'>{html.escape(story)}</div>", unsafe_allow_html=True)
    thunder = fx_narrator.thunderstorm_window(convective)
    if thunder:
        st.warning(f"Convective window: the most unstable hour is around **{thunder}** local time.")
    st.caption(
        "Generated from the wind vector, dew-point spread, pressure tendency and CAPE. "
        "It explains the model's reasoning — it is not a forecaster's narrative."
    )


def render_history_card(hybrid: dict | None, daily_frame: pd.DataFrame) -> None:
    """This Day in History: forecast vs 10–30 year reanalysis normal."""
    if not hybrid or hybrid.get("status") != "success":
        return
    climatology = hybrid.get("climatology") or {}
    if climatology.get("status") != "success":
        return

    high = low = rain = None
    daily = hybrid.get("daily")
    if daily is not None and not daily.empty:
        high = safe_float(daily.iloc[0].get("temperature_2m_max"))
        low = safe_float(daily.iloc[0].get("temperature_2m_min"))
        rain = safe_float(daily.iloc[0].get("precipitation_sum"))
    elif daily_frame is not None and not daily_frame.empty:
        high = safe_float(daily_frame.iloc[0].get("temperature_2m_max"))
        low = safe_float(daily_frame.iloc[0].get("temperature_2m_min"))
        rain = safe_float(daily_frame.iloc[0].get("precipitation_sum"))

    result = fx_narrator.this_day_in_history(
        high, low, rain,
        climatology.get("normals"),
        climatology.get("history"),
    )
    if not result["lines"]:
        return

    st.subheader("📜 This day in history")
    for line in result["lines"]:
        st.markdown(f"- {line}")
    years = result.get("years") or "multi"
    st.caption(
        f"Compared with {years}-year daily reanalysis for this calendar date "
        "(Open-Meteo archive). Reanalysis is an estimate, not a station record."
    )

    history = climatology.get("history") or []
    if history:
        with st.expander("Past years for this date"):
            st.dataframe(pd.DataFrame(history), width="stretch", hide_index=True)


# --------------------------------------------------------------------
# Live station + MetPy comfort helpers (shared by several views)
# --------------------------------------------------------------------
_COMFORT_LABELS: list[tuple[str, str, str]] = [
    ("dew_point_c", "Dew point", "°C"),
    ("wet_bulb_c", "Wet-bulb temperature", "°C"),
    ("heat_index_c", "Heat index (NOAA)", "°C"),
    ("apparent_temperature_c", "Apparent temperature (feels-like)", "°C"),
    ("wind_chill_c", "Wind chill", "°C"),
    ("mixing_ratio_g_per_kg", "Mixing ratio w", "g kg⁻¹"),
    ("vapor_pressure_hpa", "Vapour pressure e", "hPa"),
    ("vapor_pressure_deficit_hpa", "Vapour pressure deficit", "hPa"),
]


def _comfort_table(values: dict, caption: str) -> None:
    """Render a MetPy-derived comfort/index table (skips missing values)."""
    rows = [
        {"Quantity": label, "Value": _fmt(values.get(key), 2), "Unit": unit}
        for key, label, unit in _COMFORT_LABELS
        if values.get(key) is not None
    ]
    if not rows:
        st.caption("Comfort indices could not be computed from the available values.")
        return
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    st.caption(caption)


def render_live_station_card(
    result: dict | None,
    current: dict | None = None,
    *,
    include_taf: bool = False,
) -> None:
    """Show the nearest airport METAR (optionally TAF) without ever crashing.

    ``result`` is whatever :func:`weatherx.avwx_obs.fetch_live_observation`
    returned (or ``None``).  Unavailable states are explained in plain language
    instead of leaking a bare "Unavailable".
    """
    if not result:
        st.caption(
            "Live airport observation unavailable for these coordinates. "
            "Model-estimate values are still shown and labelled as estimates."
        )
        return
    if result.get("status") != "success":
        reason = result.get("reason") or "upstream station service did not respond"
        st.info(
            f"Live airport observation is not available right now ({reason}). "
            "Model-estimate values remain in use; nothing here is a station reading."
        )
        return

    station = result.get("station") or {}
    observation = result.get("observation") or {}
    st.caption("🛰️ " + observation_summary(result))

    cols = st.columns(4)
    with cols[0]:
        st.metric("Station temperature", _fmt_or_dash(observation.get("temperature_c"), 1), "°C")
    with cols[1]:
        st.metric("Station dew point", _fmt_or_dash(observation.get("dewpoint_c"), 1), "°C")
    with cols[2]:
        st.metric("Station wind", _fmt_or_dash(observation.get("wind_speed_kmh"), 1), "km/h")
    with cols[3]:
        st.metric("Flight rules", observation.get("flight_rules") or "—")

    model_temp = safe_float((current or {}).get("temperature_2m"))
    station_temp = safe_float(observation.get("temperature_c"))
    if model_temp is not None and station_temp is not None:
        st.caption(
            f"Model estimate minus station reading at nearest airport: "
            f"{model_temp - station_temp:+.1f} °C. "
            "Different locations and representativeness explain most of the gap."
        )
        if observation.get("stale"):
            st.caption(
                "⚠️ This station report is older than 3 hours, so the comparison is "
                "historical rather than a current-condition check."
            )

    clouds = ", ".join(
        layer.get("repr") or "" for layer in observation.get("clouds") or [] if layer.get("repr")
    )
    details = [
        f"Observed {observation.get('observed_at') or 'time not reported'}",
        f"{observation.get('observed_age_minutes', '–')} min old",
        f"pressure {_fmt_or_dash(observation.get('pressure_hpa'), 0)} hPa",
        f"visibility {_fmt_or_dash(observation.get('visibility_km'), 1)} km",
    ]
    if clouds:
        details.append(f"clouds {clouds}")
    if observation.get("stale"):
        details.append("⚠️ stale report")
    st.caption(" · ".join(details))
    st.caption(
        f"Raw METAR: `{observation.get('raw') or 'not returned'}` · "
        f"Source: {result.get('source')} · station {station.get('icao') or station.get('name') or 'unknown'}"
    )

    if include_taf:
        taf = result.get("taf")
        if not taf:
            st.caption("No TAF is currently available for this station (many regional airports do not issue one).")
        else:
            with st.expander("TAF — terminal aerodrome forecast"):
                st.caption(
                    f"Valid {taf.get('valid_from') or '?'} → {taf.get('valid_to') or '?'} · "
                    f"issued {taf.get('issued_at') or '?'}"
                )
                if taf.get("raw"):
                    st.caption(f"Raw TAF: `{taf['raw']}`")
                periods = taf.get("periods") or []
                if periods:
                    frame = pd.DataFrame([
                        {
                            "Period": period.get("type") or "base",
                            "From": period.get("start"),
                            "To": period.get("end"),
                            "Wind (km/h)": _fmt_or_dash(period.get("wind_speed_kmh"), 0),
                            "Visibility (km)": _fmt_or_dash(period.get("visibility_km"), 1),
                            "Flight rules": period.get("flight_rules") or "—",
                            "Conditions": ", ".join(period.get("conditions") or []),
                        }
                        for period in periods
                    ])
                    st.dataframe(frame, width="stretch", hide_index=True)
                else:
                    st.caption("The TAF was decoded but contained no usable forecast periods.")


def render_everyday_tab(
    current: dict,
    daily_frame: pd.DataFrame,
    selected_location: str,
    hourly: pd.DataFrame | None = None,
    hybrid: dict | None = None,
    rain_threshold: float = 0.1,
    latitude: float | None = None,
    longitude: float | None = None,
) -> None:
    st.header("Everyday Weather Report")

    temperature = safe_float(current.get("temperature_2m"))
    humidity = safe_float(current.get("relative_humidity_2m"))
    wind = safe_float(current.get("wind_speed_10m"))
    precipitation = safe_float(current.get("precipitation"))
    description = describe_weather_code(current.get("weather_code"))

    st.subheader(selected_location)
    st.title(f"{temperature:.1f} °C" if temperature is not None else "Temperature unavailable")
    st.write(description)

    summary_parts: list[str] = []
    if humidity is not None:
        summary_parts.append(f"Relative humidity is {humidity:.0f}%.")
    if wind is not None:
        summary_parts.append(f"Wind speed is approximately {wind:.1f} km/h.")
    if precipitation is not None:
        summary_parts.append(f"The current model estimate indicates {precipitation:.1f} mm of precipitation.")
    if summary_parts:
        st.write(" ".join(summary_parts))

    st.caption(MODEL_ESTIMATE_NOTE)

    # Nearest live airport observation (real METAR) alongside the model estimate.
    live = safe_live_observation(latitude, longitude)
    if live is not None:
        st.subheader("🛩️ Nearest airport observation (live METAR)")
        render_live_station_card(live, current)

    if hourly is not None and not hourly.empty:
        render_metric_pills(current, hourly)
        render_best_windows_card(hourly, rain_threshold)
        convective = (hybrid or {}).get("convective") if hybrid else None
        convective_frame = convective.get("frame") if isinstance(convective, dict) else None
        render_weather_story_card(current, hourly, convective_frame)
        render_history_card(hybrid, daily_frame)

    st.subheader("Daily outlook")
    if daily_frame is not None and not daily_frame.empty:
        cols = [c for c in (
            "temperature_2m_max", "temperature_2m_min", "precipitation_sum",
            "precipitation_probability_max", "wind_speed_10m_max", "sunrise", "sunset",
        ) if c in daily_frame.columns]
        out = daily_frame[["date"] + cols].rename(columns={
            "date": "Date",
            "temperature_2m_max": "Maximum temperature (°C)",
            "temperature_2m_min": "Minimum temperature (°C)",
            "precipitation_sum": "Rainfall (mm)",
            "precipitation_probability_max": "Maximum rain probability (%)",
            "wind_speed_10m_max": "Max wind (km/h)",
            "sunrise": "Sunrise",
            "sunset": "Sunset",
        })
        st.dataframe(out, width="stretch", hide_index=True)
        st.download_button(
            "Download daily outlook CSV",
            data=out.to_csv(index=False).encode("utf-8"),
            file_name="ophion_meteo_daily_outlook.csv",
            mime="text/csv",
        )


def render_forecast_tab(
    hourly: pd.DataFrame,
    rain_analysis: dict,
    rain_threshold: float,
    daily_rain: pd.DataFrame,
    hybrid: dict | None = None,
) -> None:
    st.write("Hourly forecast analysis for rainfall timing, accumulation and precipitation probability.")
    st.caption(
        f"Rain-hour threshold: {rain_threshold:.2f} mm per hour. "
        "A rain hour is an hourly forecast timestep meeting or exceeding this threshold."
    )

    cols = st.columns(4)
    with cols[0]:
        display_metric("Total rainfall", None if rain_analysis["total_mm"] is None else round(rain_analysis["total_mm"], 2), " mm")
    with cols[1]:
        display_metric("Rain hours", rain_analysis["rain_hours"], "")
    with cols[2]:
        display_metric("Forecast rain duration", rain_analysis["duration_hours"], " hours")
    with cols[3]:
        display_metric(
            "Maximum probability",
            None if rain_analysis["maximum_probability"] is None else round(rain_analysis["maximum_probability"], 1),
            " %",
        )

    st.subheader("Rain onset and cessation")
    if rain_analysis["onset"] is not None:
        cols = st.columns(2)
        with cols[0]:
            st.metric("First forecast rain hour", str(rain_analysis["onset"]))
        with cols[1]:
            st.metric("Last forecast rain hour", str(rain_analysis["cessation"]))
        st.caption(
            "First and last forecast rain timesteps within the selected period. "
            "They do not necessarily represent one continuous rainfall event."
        )
    else:
        st.info("No hourly timestep meets the selected rainfall threshold in this forecast period.")

    st.subheader("Period statistics (model data)")
    stats = period_summary(hourly)
    pretty = {k.replace("_", " "): v for k, v in stats.items()}
    st.dataframe(pd.DataFrame([{"Statistic": k, "Value": _cell(v)} for k, v in pretty.items()]),
                 width="stretch", hide_index=True)

    st.subheader("Hourly rainfall forecast")
    required_cols = {"time", "precipitation", "precipitation_probability"}
    if hourly is None or hourly.empty or not required_cols.issubset(set(hourly.columns)):
        st.info("Hourly precipitation data is temporarily unavailable for this provider response.")
        return
    ensemble = (hybrid or {}).get("ensemble") if hybrid else None
    figure = rainfall_outlook_figure(hourly, ensemble=ensemble, rain_threshold=rain_threshold)
    if figure is not None:
        st.plotly_chart(figure, width="stretch")
        st.caption(
            "Bars are hourly model rain, the green line is cumulative accumulation and the "
            "shaded band is the ECMWF/GFS/ICON min–max range. Daily totals in the cards below "
            "are the sum of the same hourly bars."
        )
    else:
        chart_frame = hourly[["time", "precipitation", "precipitation_probability"]].copy().set_index("time")
        st.line_chart(chart_frame, y=["precipitation", "precipitation_probability"])
        st.caption(
            "Plotly is unavailable, so this fallback chart mixes rainfall (mm) and "
            "precipitation probability (%). Compare individual values in the table below."
        )

    if ensemble and ensemble.get("status") == "success":
        precip_figure = ensemble_precipitation_figure(
            ensemble.get("mean"), ensemble.get("low"), ensemble.get("high"),
            hybrid=(hybrid or {}).get("hybrid"),
        )
        if precip_figure is not None:
            st.markdown("**Multi-model precipitation spread vs OPHION corrected**")
            st.plotly_chart(precip_figure, width="stretch")
            st.caption(
                "Shaded area is the model range; the green line is the OPHION hybrid. "
                "A wide band means the models disagree about rain timing or amount."
            )

    st.subheader("Hourly forecast data")
    required_all = {
        "time", "temperature_2m", "relative_humidity_2m", "dew_point_2m",
        "precipitation", "precipitation_probability", "wind_speed_10m",
        "wind_gusts_10m", "wind_direction_10m", "weather_code",
    }
    if hourly is None or hourly.empty or not required_all.issubset(set(hourly.columns)):
        st.info("Hourly forecast data is temporarily unavailable for this provider response.")
        return
    display_frame = hourly[[
        "time", "temperature_2m", "relative_humidity_2m", "dew_point_2m",
        "precipitation", "precipitation_probability", "wind_speed_10m",
        "wind_gusts_10m", "wind_direction_10m", "weather_code",
    ]].copy().rename(columns={
        "time": "Time",
        "temperature_2m": "Temperature °C",
        "relative_humidity_2m": "Humidity %",
        "dew_point_2m": "Dew point °C",
        "precipitation": "Precipitation mm",
        "precipitation_probability": "Rain probability %",
        "wind_speed_10m": "Wind km/h",
        "wind_gusts_10m": "Gusts km/h",
        "wind_direction_10m": "Wind dir °",
        "weather_code": "Weather code",
    })
    st.dataframe(display_frame, width="stretch", hide_index=True)
    st.download_button(
        "Download hourly forecast CSV",
        data=display_frame.to_csv(index=False).encode("utf-8"),
        file_name="ophion_meteo_hourly_forecast.csv",
        mime="text/csv",
    )

    st.subheader("Daily rainfall accumulation")
    if not daily_rain.empty and "rainfall_mm" in daily_rain.columns:
        st.bar_chart(daily_rain.set_index("date")["rainfall_mm"], y_label="Rainfall (mm)")
        st.dataframe(daily_rain, width="stretch", hide_index=True)


def _render_convective_panel(hybrid: dict | None) -> None:
    convective = (hybrid or {}).get("convective") if hybrid else None
    frame = convective.get("frame") if isinstance(convective, dict) else None
    if frame is None or frame.empty:
        st.info(
            "Convective diagnostics (CAPE, CIN, lifted index, boundary layer, 850/500 hPa) "
            "are unavailable for this location right now."
        )
        return

    row = _nearest_row(frame, datetime.now())
    if row is None:
        st.info("No convective timestep matched the current hour.")
        return

    cape = safe_float(row.get("cape"))
    cin = safe_float(row.get("convective_inhibition"))
    lifted = safe_float(row.get("lifted_index"))
    blh = safe_float(row.get("boundary_layer_height"))
    wet_bulb = safe_float(row.get("wet_bulb_temperature_2m"))
    t850 = safe_float(row.get("temperature_850hPa"))
    t500 = safe_float(row.get("temperature_500hPa"))

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("CAPE", "—" if cape is None else f"{cape:.0f} J/kg",
                  help=fx_narrator.metric_hint("cape"))
    with c2:
        st.metric("CIN", "—" if cin is None else f"{cin:.0f} J/kg",
                  help=fx_narrator.metric_hint("cin"))
    with c3:
        st.metric("Lifted index", "—" if lifted is None else f"{lifted:.1f}",
                  help=fx_narrator.metric_hint("lifted_index"))
    with c4:
        st.metric("Boundary layer", "—" if blh is None else f"{blh:.0f} m")

    c5, c6, c7, c8 = st.columns(4)
    with c5:
        st.metric("Wet-bulb temperature", "—" if wet_bulb is None else f"{wet_bulb:.1f} °C")
    with c6:
        st.metric("850 hPa temperature", "—" if t850 is None else f"{t850:.1f} °C")
    with c7:
        st.metric("500 hPa temperature", "—" if t500 is None else f"{t500:.1f} °C")
    with c8:
        wind850 = safe_float(row.get("wind_speed_850hPa"))
        dir850 = safe_float(row.get("wind_direction_850hPa"))
        st.metric(
            "850 hPa wind",
            "—" if wind850 is None else f"{wind850:.0f} km/h {cardinal_direction(dir850)}",
        )

    columns = [c for c in (
        "time", "cape", "convective_inhibition", "lifted_index",
        "boundary_layer_height", "wet_bulb_temperature_2m",
        "temperature_850hPa", "temperature_500hPa",
        "wind_speed_850hPa", "wind_direction_850hPa",
        "wind_speed_500hPa", "geopotential_height_500hPa",
    ) if c in frame.columns]
    st.dataframe(frame[columns].head(12), width="stretch", hide_index=True)
    st.caption(
        "Open-Meteo model diagnostics, not soundings. CAPE/CIN are grid-scale estimates; "
        "a real radiosonde or local forecaster is authoritative."
    )


def _render_model_comparison(hybrid: dict | None, weather: dict, current: dict) -> None:
    if not hybrid or hybrid.get("status") != "success":
        st.info("Multi-model comparison is unavailable right now.")
        return

    ensemble = hybrid.get("ensemble") or {}
    provenance = hybrid.get("provenance") or {}
    st.markdown(
        _pill(f"Provenance: {provenance.get('badge', 'Unknown')}", "info")
        + "".join(_pill(layer, "soft") for layer in provenance.get("layers", [])),
        unsafe_allow_html=True,
    )

    if ensemble.get("status") != "success":
        st.warning("The multi-model ensemble did not respond; a single-model baseline is shown.")
        return

    agreement = ensemble.get("agreement") or {}
    st.caption(fx_narrator.model_agreement_text(agreement))

    choice = st.radio(
        "Emphasise series",
        ["OPHION Hybrid Corrected", "ECMWF IFS", "NOAA GFS", "DWD ICON"],
        horizontal=True,
        key="model_compare_choice",
    )
    highlight = {
        "ECMWF IFS": "ecmwf_ifs025",
        "NOAA GFS": "gfs_seamless",
        "DWD ICON": "icon_seamless",
    }.get(choice)

    figure = ensemble_temperature_figure(
        ensemble.get("mean"),
        ensemble.get("low"),
        ensemble.get("high"),
        models=ensemble.get("models"),
        hybrid=hybrid.get("hybrid"),
        highlight=highlight,
    )
    if figure is not None:
        st.plotly_chart(figure, width="stretch")
        st.caption(
            "Dotted lines are individual models, the grey line is the ensemble mean, the "
            "shaded band is the model spread and the blue line is the OPHION corrected forecast."
        )

    # ---- Live nearest-station comparison ----
    st.markdown("**Live nearest-station comparison**")
    metar = hybrid.get("metar") or {}
    if metar.get("status") == "success":
        nowcast = hybrid.get("nowcast") or {}
        residuals = nowcast.get("residuals") or {}
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.metric("Station", metar.get("station") or "—")
        with c2:
            st.metric("Distance", f"{metar.get('distance_km', '—')} km")
        with c3:
            st.metric("Observation age", f"{metar.get('age_minutes', 0):.0f} min")
        with c4:
            temp_bias = residuals.get("temperature_2m")
            st.metric("Live T bias", "—" if temp_bias is None else f"{temp_bias:+.1f} °C",
                      help="Observed minus raw model at the observation hour.")
        st.caption(f"Raw METAR: `{metar.get('raw') or 'not returned'}`")
        if residuals:
            st.caption(
                "Residual nudging applied: "
                + ", ".join(f"{k} {v:+.1f}" for k, v in residuals.items())
                + ". The correction decays as exp(−h/3) over the next 6 hours."
            )
    else:
        fallback = safe_live_observation(hybrid.get("latitude"), hybrid.get("longitude"))
        if fallback and fallback.get("status") == "success":
            st.info(
                "The hybrid pipeline could not use a live METAR for residual nudging on this run, "
                "but a direct avwx station observation is available for diagnostics. "
                "It is shown for comparison only; no residual nudging was applied."
            )
            render_live_station_card(fallback, current)
        else:
            reason = None
            if isinstance(metar, dict):
                reason = metar.get("reason")
            if not reason and fallback:
                reason = fallback.get("reason")
            detail = f" Upstream message: {reason}." if reason else ""
            st.info(
                "No live METAR station was reachable for this point, so the hybrid falls back to the "
                f"multi-model ensemble without station nudging — provenance says so.{detail}"
            )

    # ---- Verification scoreboard ----
    st.markdown("**Verification scoreboard**")
    scoreboard = hybrid.get("scoreboard") or {}
    if scoreboard.get("status") == "ok":
        raw_stats = scoreboard.get("raw") or {}
        corr_stats = scoreboard.get("corrected") or {}
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.metric("Matched hours", scoreboard.get("n", 0))
        with c2:
            st.metric("Raw MAE", f"{raw_stats.get('mae')} °C")
        with c3:
            st.metric("OPHION MAE", f"{corr_stats.get('mae')} °C")
        with c4:
            st.metric("OPHION RMSE", f"{corr_stats.get('rmse')} °C")
    else:
        st.info(
            "No matched forecast/observation pairs have accumulated yet. The scoreboard fills "
            "in as live METAR observations are recorded, or train the local model below to "
            "score it on archived model-vs-truth pairs."
        )

    calibration = hybrid.get("calibration")
    if calibration:
        metrics = calibration.get("metrics") or {}
        st.success(
            f"ML calibration active ({calibration.get('kind')}): "
            f"archived-pair MAE {metrics.get('corrected_mae')} °C vs raw {metrics.get('raw_mae')} °C "
            f"({metrics.get('improvement_pct')}% improvement, n={metrics.get('n')})."
        )
    else:
        st.caption(
            "No local ML calibration is cached yet. The hybrid currently uses the multi-model "
            "baseline, reanalysis climatology and live station nudging."
        )

    latitude = hybrid.get("latitude")
    longitude = hybrid.get("longitude")
    if latitude is not None and longitude is not None:
        if st.button("🎯 Train local calibration for this location", key="train_ml_btn"):
            with st.spinner(
                "Fetching archived model/truth pairs and training the local MOS model "
                "(first run only; ~30 s)…"
            ):
                result = cached_train_model(float(latitude), float(longitude), 30)
            if result.get("status") == "success":
                st.success(
                    f"Trained on {result.get('pairs')} pairs. Reloading the hybrid forecast…"
                )
                cached_hybrid.clear()
                st.rerun()
            else:
                st.warning(result.get("reason", "Training failed."))


def render_meteorologist_tab(
    current: dict,
    hourly: pd.DataFrame,
    weather: dict,
    hybrid: dict | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> None:
    st.write(
        "Inspect model-derived atmospheric parameters, study derived thermodynamics "
        "and wind conventions, and prepare a limited SYNOP core sequence from "
        "manually entered station observations."
    )
    if latitude is None:
        latitude = weather.get("requested_latitude") or weather.get("latitude")
    if longitude is None:
        longitude = weather.get("requested_longitude") or weather.get("longitude")
    with st.expander("📖 How to read this tab (and what's honest vs. derived)"):
        st.markdown(
            """
- **Raw values** come from **Open-Meteo (model estimates)**, *not* automatic station observations.
- **Derived** values (e_s, e_a, VPD, mixing ratio, q, T_v, ρ, …) are **computed locally** from
  those model values for study; they are not independent observations. Formulas + units are shown.
- **MetPy comfort indices** (dew point, wet-bulb, heat index, feels-like, wind chill) are also
  computed locally; the **nearest-airport METAR/TAF** (avwx) is a *real observation* and is
  labelled separately from every model-derived number.
- **Wind direction** is *where wind blows FROM* (meteorological convention); arrow points where it goes TO.
- **Pressure:** *surface* = station elevation; *MSL/QNH* = reduced to sea level.
- **SYNOP** output is a **partial FM-12 core sequence**, not an operational report.
- **Meteorological code lab** can **show**, **encode**, and **decode** SYNOP / METAR / WMO weather codes,
  with **real** data (live METAR; real SYNOP samples; real observed re-encoding); decoding is **partial**.
- See **📚 Reference & Exercises** in this workspace for a WMO-code table, unit conversions, and exercises.
"""
        )

    # ---- Atmospheric parameters -----------------------------------
    st.subheader("Atmospheric parameters")
    parameters = {
        "Air temperature (°C)": current.get("temperature_2m"),
        "Air temperature (K)": _kelvin(current.get("temperature_2m")),
        "Dew point (°C)": current.get("dew_point_2m"),
        "Relative humidity (%)": current.get("relative_humidity_2m"),
        "Apparent temperature (°C)": current.get("apparent_temperature"),
        "Surface pressure (hPa)": current.get("surface_pressure"),
        "Mean sea-level pressure (hPa)": current.get("pressure_msl"),
        "Wind speed (km/h)": current.get("wind_speed_10m"),
        "Wind speed (m/s)": _fmt(kmh_to_ms(safe_float(current.get("wind_speed_10m")) or 0), 2),
        "Wind speed (knots)": _fmt(kmh_to_knots(safe_float(current.get("wind_speed_10m")) or 0), 2),
        "Wind direction (° FROM)": current.get("wind_direction_10m"),
        "Wind direction (compass)": cardinal_direction(current.get("wind_direction_10m")),
        "Wind gusts (km/h)": current.get("wind_gusts_10m"),
        "Cloud cover (%)": current.get("cloud_cover"),
        "Precipitation (mm)": current.get("precipitation"),
        "Rain (mm)": current.get("rain"),
        "Showers (mm)": current.get("showers"),
        "Weather code (WMO)": current.get("weather_code"),
        "Weather condition": describe_weather_code(current.get("weather_code")),
    }
    st.dataframe(
        pd.DataFrame([{"Parameter": k, "Value": _cell(v)} for k, v in parameters.items()]),
        width="stretch", hide_index=True,
    )

    # ---- Derived thermodynamics -----------------------------------
    st.subheader("Derived thermodynamics (computed locally from model data)")
    st.caption(
        "Diagnostic quantities derived from temperature, dew point, RH and pressure. "
        "They are not independent observations. Tetens/Magnus saturation formula; "
        "R_d = 287.05 J kg⁻¹ K⁻¹."
    )
    temp = safe_float(current.get("temperature_2m"))
    dew = safe_float(current.get("dew_point_2m"))
    rh = safe_float(current.get("relative_humidity_2m"))
    pressure = safe_float(current.get("surface_pressure")) or safe_float(current.get("pressure_msl"))
    thermo = derived_thermodynamics(temp, dew, rh, pressure)

    rows = [
        ("Temperature (K)", thermo["temperature_kelvin"], "K = °C + 273.15"),
        ("Saturation vapour pressure e_s(T)", thermo["saturation_vapor_pressure_hpa"], "hPa; e_s = 6.112·exp(17.62T/(243.12+T))"),
        ("Actual vapour pressure e_a", thermo["vapor_pressure_hpa"], "hPa; e_a = e_s(T_d), else e_s(T)·RH/100"),
        ("Vapour pressure deficit VPD", thermo["vapor_pressure_deficit_hpa"], "hPa; VPD = e_s − e_a"),
        ("Dew-point deficit (spread)", thermo["dew_point_deficit_c"], "°C; T − T_d"),
        ("RH recomputed from T & T_d", thermo["relative_humidity_recomputed"], "%; 100·e_s(T_d)/e_s(T)"),
        ("Mixing ratio w", thermo["mixing_ratio_g_per_kg"], "g kg⁻¹; w = 622·e/(p−e)"),
        ("Specific humidity q", thermo["specific_humidity_g_per_kg"], "g kg⁻¹; q = 622·e/(p−0.378·e)"),
        ("Virtual temperature T_v", thermo["virtual_temperature_c"], "°C; T_v = T_k·(1+0.61w) − 273.15"),
        ("Air density ρ", thermo["air_density_kg_m3"], "kg m⁻³; ρ = p/(R_d·T_v)"),
    ]
    st.dataframe(
        pd.DataFrame([{"Quantity": name, "Value": _fmt(val, 3), "Definition / units": note} for name, val, note in rows]),
        width="stretch", hide_index=True,
    )

    # ---- MetPy comfort / heat-stress indices ----------------------
    st.subheader("Comfort & heat-stress indices (MetPy)")
    st.caption(
        "Computed locally with **MetPy** from the model's temperature, relative humidity, "
        "wind speed and pressure. Diagnostic indices only — they are derived from model "
        "estimates, not measured at a station."
    )
    model_wind = safe_float(current.get("wind_speed_10m"))
    model_comfort = comfort_indices(temp, rh, model_wind, pressure)
    _comfort_table(
        model_comfort,
        "MetPy engines: dew point from RH, wet-bulb from p/T/Td, heat index, apparent "
        "temperature and wind chill. Pure-math fallbacks are used only if MetPy is "
        "unavailable or returns an implausible value.",
    )

    # ---- Nearest live station (real observation) ------------------
    st.subheader("🛩️ Nearest live station (METAR / TAF)")
    st.caption(
        "Real airport observations near the selected coordinates, decoded with avwx. "
        "They complement the model estimate; differences come from location and "
        "representativeness, not from a bug in either source."
    )
    load_taf = st.checkbox(
        "Also fetch the TAF (one extra, queued request)",
        value=False,
        key="live_station_taf",
        help=(
            "The METAR already answers the current-conditions question. The TAF is "
            "requested only when you tick this box, so the app never bursts the "
            "station API with every layer at once."
        ),
    )
    live = safe_live_observation(latitude, longitude, include_taf=load_taf)
    render_live_station_card(live, current, include_taf=load_taf)
    if live and live.get("status") == "success":
        observation = live.get("observation") or {}
        station_comfort = comfort_indices(
            observation.get("temperature_c"),
            observation.get("relative_humidity_pct"),
            observation.get("wind_speed_kmh"),
            observation.get("pressure_hpa"),
        )
        st.markdown("**Station-derived comfort indices (MetPy)**")
        _comfort_table(
            station_comfort,
            "Derived from the airport METAR (not the model). Useful for a reality check "
            "against the model-based table above.",
        )

    # ---- Convective & synoptic diagnostics ------------------------
    st.subheader("Convective & synoptic diagnostics")
    _render_convective_panel(hybrid)

    # ---- Multi-model comparison & verification --------------------
    st.subheader("Model comparison & verification")
    _render_model_comparison(hybrid, weather, current)

    # ---- Wind ------------------------------------------------------
    st.subheader("Wind")
    wind_kmh = safe_float(current.get("wind_speed_10m"))
    beaufort = beaufort_scale(wind_kmh)
    cols = st.columns(3)
    with cols[0]:
        st.metric("Speed km/h · m/s · knots",
                  "—" if wind_kmh is None else f"{wind_kmh:.1f} · {kmh_to_ms(wind_kmh):.1f} · {kmh_to_knots(wind_kmh):.1f}")
    with cols[1]:
        _dir = safe_float(current.get("wind_direction_10m"))
        st.metric("Direction (FROM)", "Unavailable" if _dir is None else f"{_dir:.0f}° {cardinal_direction(_dir)}")
    with cols[2]:
        st.metric("Beaufort", f"B{beaufort['number']} {beaufort['name']}")
    st.caption(beaufort["description"] + ". Wind direction is where wind blows FROM; calm/variable conventions differ in SYNOP.")

    st.divider()
    _render_synop_section()

    st.divider()
    _render_nasa_power(weather)

    st.divider()
    _render_code_lab(weather, current)

    st.divider()
    _render_provenance(weather, current)


def _render_synop_section() -> None:
    st.subheader("Manual SYNOP core sequence helper")
    st.warning(
        "This produces a PARTIAL SYNOP core sequence only. It is not a complete "
        "operational SYNOP report and must not be transmitted as an official "
        "observation without the remaining required code groups and national validation."
    )
    st.write(
        "Enter actual station observations and an authorized WMO station identifier. "
        "Do not use model estimates as measured station observations. "
        "Wind speed is in knots; choose iw=3 (estimated) or iw=4 (anemometer)."
    )

    with st.form("synop_form"):
        station_id = st.text_input(
            "Official five-digit WMO station identifier",
            max_chars=5, placeholder="Enter verified station ID",
        )
        observation_date = st.date_input("Observation date (UTC)", value=datetime.now(timezone.utc).date())
        observation_hour = st.selectbox("Observation hour (UTC)", list(range(24)), index=0,
                                        help="Synoptic hours are typically 00/06/12/18 UTC.")
        wind_indicator = st.selectbox(
            "Wind indicator (iw)", options=[3, 4],
            format_func=lambda v: "3 - Estimated wind speed in knots" if v == 3 else "4 - Anemometer-measured wind speed in knots",
        )
        cloud_oktas = st.number_input("Total cloud amount (oktas)", min_value=0, max_value=8, value=0)
        wind_direction = st.number_input("Observed wind direction (degrees FROM)", min_value=0, max_value=360, value=180)
        wind_speed_knots = st.number_input("Observed wind speed (knots)", min_value=0.0, max_value=99.0, value=5.0)
        temperature_c = st.number_input("Observed air temperature (°C)", min_value=-99.9, max_value=99.9, value=25.0)
        dew_point_c = st.number_input("Observed dew point (°C)", min_value=-99.9, max_value=99.9, value=20.0)
        submit_synop = st.form_submit_button("Generate partial SYNOP sequence")

    if not submit_synop:
        return

    try:
        observation_time = datetime(
            observation_date.year, observation_date.month, observation_date.day,
            int(observation_hour), 0, tzinfo=timezone.utc,
        )
        synop_code = encode_synop_core(
            station_id=station_id,
            observation_time=observation_time,
            wind_indicator=int(wind_indicator),
            cloud_oktas=int(cloud_oktas),
            wind_direction=int(wind_direction),
            wind_speed_knots=float(wind_speed_knots),
            temperature_c=float(temperature_c),
            dew_point_c=float(dew_point_c),
        )
    except ValueError as error:
        st.error(str(error))
        return

    st.success("Partial SYNOP core sequence generated.")
    st.code(synop_code, language="text")

    st.markdown("**Group-by-group breakdown**")
    st.dataframe(
        pd.DataFrame(synop_breakdown(synop_code)),
        width="stretch", hide_index=True,
    )
    st.warning(
        "This sequence omits the mandatory iRixhVV group and other potentially "
        "required or applicable groups. It has not been validated against a "
        "complete WMO/national reporting procedure."
    )
    with st.expander("What this partial SYNOP omits"):
        for item in SYNOP_GROUPS_OMITTED:
            st.write(f"- {item}")


def _render_nasa_power(weather: dict) -> None:
    """Cross-check location against NASA POWER agroclimatology."""
    st.subheader("🛰️ Cross-check accuracy: NASA POWER agroclimatology")
    st.caption(
        "Second, independent **satellite/reanalysis** source (NASA POWER, `community=AG`, "
        "no key). Compare against Open-Meteo above to judge accuracy. Not a station "
        "observation; not guaranteed."
    )
    latitude = weather.get("latitude")
    longitude = weather.get("longitude")
    if st.button("Fetch NASA POWER daily data for this location", key="nasa_power_btn"):
        # NASA POWER has a few-day latency; query a completed window.
        end = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y%m%d")
        result = fetch_nasa_power(latitude, longitude, days_back=10, end=end)
        if result.get("status") != "success":
            st.error("NASA POWER unavailable: " + result.get("reason", "unknown"))
            return
        st.success(f"NASA POWER · {result['start']} → {result['end']} · grid {result.get('grid_coordinates')}")
        frame = nasa_power_daily_frame(result)
        if not frame.empty:
            st.dataframe(frame, width="stretch", hide_index=True)
            st.download_button("Download NASA POWER CSV", data=frame.to_csv(index=False).encode("utf-8"),
                               file_name="nasa_power.csv", mime="text/csv", key="nasa_power_csv")
        with st.expander("Parameters & units"):
            st.json(result.get("units", {}))
        st.caption("data_type: satellite_reanalysis_estimate · source: NASA POWER")


def _render_code_lab(weather: dict | None = None, current: dict | None = None) -> None:
    """Show, encode and decode meteorological codes (SYNOP + METAR)."""
    st.subheader("Meteorological code lab — show, encode & decode (real data)")
    with st.expander("What are 'meteorological codes'? (plain explanation)"):
        st.markdown(
            """
- **Meteorological codes** are compact standardized messages.
- **SYNOP (FM-12):** land surface synoptic report. Here we *encode* observations and *decode* real reports.
- **METAR (FM-15):** aerodrome observation. Here we *encode*, *decode*, and *fetch live real* METAR.
- **WMO weather codes (WW):** integer codes for current weather (e.g. `61` = slight rain); shown + a full table.
- This app produces a **partial** SYNOP core, **not** an official transmittable WMO message;
  model estimates are never encoded as real observations.
"""
        )
    st.caption(
        "WMO/ICAO coded messages. **SYNOP** (FM-12, land surface synoptic) above encodes observations; "
        "**METAR** (FM-15, aerodrome) carries real station observations. Decoding is partial and for study."
    )

    real_synop = "AAXX 29004 03772 07142 82903 10110 20103 30134 40165 52010 60011 761// 88/// 333 55/// 20071 55300 20000 60015 88/03 91007 90710 91107"
    real_metar = "KJFK 291751Z 21009KT 10SM FEW200 BKN250 11/03 A3003 RMK SLP170 T01060033 10128 20050 58002"

    # ---------------- DECODE ----------------
    st.markdown("#### Decode a meteorological code")
    fmt = st.radio("Code format", ["SYNOP (FM-12)", "METAR (FM-15)"], horizontal=True, key="code_lab_fmt")
    if fmt.startswith("SYNOP"):
        message = st.text_area("SYNOP message", value=real_synop, height=90, key="decode_synop_input")
        if st.button("Decode SYNOP", key="decode_synop_btn"):
            try:
                decoded = decode_synop(message)
                _show_decoded_message(message, decoded)
            except ValueError as error:
                st.error(str(error))
    else:
        message = st.text_area("METAR message", value=real_metar, height=90, key="decode_metar_input")
        col = st.columns([1, 1, 3])
        with col[0]:
            if st.button("Decode METAR", key="decode_metar_btn"):
                _show_decoded_message(message, decode_metar(message))
        with col[1]:
            station = st.text_input("ICAO station", value="KJFK", max_chars=4, key="live_metar_station")
        with col[2]:
            if st.button("Fetch & decode LIVE METAR (real data)", key="live_metar_btn"):
                result = fetch_live_metar(station)
                if result["status"] != "success":
                    st.error(result.get("reason", "Unavailable"))
                else:
                    st.success(f"Real observation from {result['source']}")
                    if result.get("retrieved_line"):
                        st.caption("Feed line: " + result["retrieved_line"])
                    _show_decoded_message(result["message"], result["decoded"])

    # ---------------- REAL-DATA ROUND TRIP ----------------
    st.markdown("#### Real-data round trip: fetch real METAR → re-encode → re-decode")
    rt = st.columns([1, 1, 3])
    with rt[0]:
        rt_station = st.text_input("ICAO station", value="KJFK", max_chars=4, key="roundtrip_station")
    with rt[1]:
        st.write("")
        st.write("")
        rt_go = st.button("Run round trip on live real data", key="roundtrip_btn")
    if rt_go:
        res = fetch_live_metar(rt_station)
        if res["status"] != "success":
            st.error(res.get("reason", "Unavailable"))
        else:
            d = res["decoded"]
            st.caption("Raw real observation:")
            st.code(res["message"], language="text")
            time_str = (
                f"{d['day']:02d}{d['hour']:02d}{d['minute']:02d}Z"
                if d.get("day") is not None else datetime.now(timezone.utc).strftime("%d%H%MZ")
            )
            clouds = [
                (c["cover"], int(c["base_ft"] or 0))
                for c in d.get("clouds", [])
                if c.get("cover") in ("FEW", "SCT", "BKN", "OVC")
            ]
            rebuilt = encode_metar(
                station=d["station"] or rt_station.strip().upper(),
                observation_time_utc=time_str,
                wind_direction_deg=d.get("wind_direction_deg"),
                wind_speed_kt=d.get("wind_speed_kt") or 0.0,
                temperature_c=(d.get("precise_temperature_c") if d.get("precise_temperature_c") is not None else d.get("temperature_c") or 0.0),
                dew_point_c=(d.get("precise_dew_point_c") if d.get("precise_dew_point_c") is not None else d.get("dew_point_c") or 0.0),
                visibility_m=int(d.get("visibility_m") or 9999),
                wind_gust_kt=d.get("wind_gust_kt"),
                clouds=clouds or None,
                altimeter_hpa=d.get("qnh_hpa") or d.get("altimeter_hpa") or d.get("sea_level_pressure_hpa"),
            )
            st.success("Re-encoded from real observation (approximate; subset of elements).")
            _show_decoded_message(rebuilt, decode_metar(rebuilt))

    # ---------------- GENERATE FOR THIS LOCATION ----------------
    _render_generate_for_location(weather or {}, current or {})

    # ---------------- ENCODE (METAR) ----------------
    st.markdown("#### Encode a meteorological code (METAR)")
    st.caption("Build a METAR from **real observed** values (not model estimates). SYNOP encoding is in the helper above.")
    with st.form("metar_encode_form"):
        c1, c2, c3 = st.columns(3)
        with c1:
            station = st.text_input("ICAO station", value="KJFK", max_chars=4)
            obs_time = st.text_input("Observation time (DDHHMMZ)", value=datetime.now(timezone.utc).strftime("%d%H%MZ"))
        with c2:
            wind_dir = st.number_input("Wind direction (° FROM)", min_value=0, max_value=360, value=180)
            wind_kt = st.number_input("Wind speed (knots)", min_value=0.0, value=5.0)
            gust = st.number_input("Wind gust (knots, 0=none)", min_value=0.0, value=0.0)
        with c3:
            temp = st.number_input("Air temperature (°C)", value=20.0)
            dew = st.number_input("Dew point (°C)", value=15.0)
            qnh = st.number_input("QNH (hPa)", min_value=800.0, max_value=1100.0, value=1013.0)
        vis = st.number_input("Visibility (m)", min_value=0, value=9999)
        cloud_cover = st.selectbox("Cloud", ["SKC", "FEW", "SCT", "BKN", "OVC"], index=0)
        cloud_base = st.number_input("Cloud base (ft)", min_value=0, value=20000, step=100)
        submit = st.form_submit_button("Encode METAR")

    if submit:
        try:
            clouds = None if cloud_cover == "SKC" else [(cloud_cover, int(cloud_base))]
            built = encode_metar(
                station=station, observation_time_utc=obs_time,
                wind_direction_deg=int(wind_dir), wind_speed_kt=float(wind_kt),
                temperature_c=float(temp), dew_point_c=float(dew),
                visibility_m=int(vis), wind_gust_kt=(float(gust) or None),
                clouds=clouds, altimeter_hpa=float(qnh),
            )
            st.success("METAR encoded.")
            st.code(built, language="text")
            st.markdown("**Round-trip decode check**")
            _show_decoded_message(built, decode_metar(built))
        except ValueError as error:
            st.error(str(error))


def _show_decoded_message(raw: str, decoded: dict) -> None:
    st.markdown("**Raw message**")
    st.code(raw.strip(), language="text")

    fmt = decoded.get("format", "METAR")
    if fmt == "SYNOP":
        keys = [
            ("report_type", "Report type"), ("station_id", "Station (IIiii)"),
            ("day", "Day"), ("hour_utc", "Hour UTC"), ("wind_indicator", "Wind indicator iw"),
            ("cloud_oktas", "Cloud N (oktas)"), ("cloud_oktas_meaning", "Cloud meaning"),
            ("wind_direction_deg", "Wind dir ° (FROM)"), ("wind_variable", "Wind variable"),
            ("wind_speed_knots", "Wind speed knots"), ("temperature_c", "Temperature °C"),
            ("dew_point_c", "Dew point °C"), ("station_pressure_hpa", "Station pressure hPa"),
            ("sea_level_pressure_hpa", "Sea-level pressure hPa"), ("pressure_tendency", "Pressure tendency"),
            ("pressure_change_hpa", "Pressure change hPa"), ("precipitation_mm", "Precipitation mm"),
            ("present_weather_ww", "Present weather ww (WMO 4677)"), ("iRixhVV", "iRixhVV"),
        ]
        rows = [{"Field": label, "Value": _cell(decoded.get(key))} for key, label in keys]
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        if decoded.get("section1_extra"):
            st.caption("Additional section-1 groups (not fully decoded): " + ", ".join(decoded["section1_extra"]))
        if decoded.get("sections"):
            with st.expander("Additional sections (raw, not fully decoded)"):
                st.json(decoded["sections"])
    else:
        keys = [
            ("type", "Type"), ("station", "Station"), ("observation_time_utc", "Observed UTC"),
            ("automatic", "AUTO"), ("corrected", "COR"), ("wind_direction_deg", "Wind dir ° (FROM)"),
            ("wind_direction_cardinal", "Wind cardinal"), ("wind_variable", "Wind variable"),
            ("wind_speed_kt", "Wind knots"), ("wind_speed_ms", "Wind m/s"), ("wind_speed_kmh", "Wind km/h"),
            ("wind_gust_kt", "Gust knots"), ("wind_variability", "Wind variability"),
            ("visibility_m", "Visibility m"), ("visibility_sm", "Visibility SM"), ("cavok", "CAVOK"),
            ("temperature_c", "Temperature °C"), ("dew_point_c", "Dew point °C"),
            ("relative_humidity_pct", "RH recomputed %"), ("precise_temperature_c", "Precise T °C"),
            ("precise_dew_point_c", "Precise Td °C"), ("altimeter_inhg", "Altimeter inHg"),
            ("altimeter_hpa", "Altimeter hPa"), ("qnh_hpa", "QNH hPa"),
            ("sea_level_pressure_hpa", "SLP hPa (RMK)"), ("sky_clear", "Sky clear"),
            ("vertical_visibility_ft", "Vertical visibility ft"),
        ]
        rows = [{"Field": label, "Value": _cell(decoded.get(key))} for key, label in keys]
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

        if decoded.get("weather"):
            st.markdown("**Weather phenomena**")
            st.dataframe(pd.DataFrame(decoded["weather"]), width="stretch", hide_index=True)
        if decoded.get("clouds"):
            st.markdown("**Clouds**")
            st.dataframe(pd.DataFrame(decoded["clouds"]), width="stretch", hide_index=True)
        if decoded.get("remarks_raw"):
            with st.expander("Remarks (RMK, raw)"):
                st.text(decoded["remarks_raw"])

    st.caption(decoded.get("notes", "Partial decode for study; not full WMO validation."))


def _render_generate_for_location(weather: dict, current: dict) -> None:
    """Generate a METAR + SYNOP for THIS location; ask if no real station."""
    st.markdown("#### Generate METAR & SYNOP for **this location**")
    st.caption(
        "Real station observation when a real station is available; otherwise a "
        "**clearly-labelled synthetic draft** from model data; **if there's no real "
        "station and no data, it asks you** for what's missing. Never presents "
        "model data as an official observation."
    )
    latitude = weather.get("latitude")
    longitude = weather.get("longitude")
    st.caption(f"Location: {latitude}, {longitude}")

    c1, c2 = st.columns(2)
    with c1:
        icao = st.text_input("ICAO station (real, 4 letters) — blank if none", key="gen_icao", max_chars=4)
    with c2:
        wmo = st.text_input("WMO station id (real, 5 digits) — blank if none", key="gen_wmo", max_chars=5)

    allow_draft = st.checkbox("Also show a synthetic draft from model data (not official)", value=True, key="gen_draft")

    g1, g2 = st.columns(2)
    with g1:
        gen_metar = st.button("Generate METAR for this location", key="gen_metar_btn", width="stretch")
    with g2:
        gen_synop = st.button("Generate SYNOP for this location", key="gen_synop_btn", width="stretch")

    if gen_metar:
        result = generate_metar_for_location(
            latitude, longitude, station=icao or None,
            model_current=current if allow_draft else None,
        )
        _show_generated(result)

    if gen_synop:
        result = generate_synop_for_location(
            latitude, longitude, wmo_station_id=wmo or None,
            model_current=current if allow_draft else None,
        )
        _show_generated(result)


def _show_generated(result: dict) -> None:
    fmt = result.get("format", "")
    mode = result.get("mode")
    if mode == "needs_input":
        st.warning("❓ **Needs input — not at a real station.** " + (result.get("ask") or ""))
        missing = result.get("missing") or []
        if missing:
            st.markdown("**Please provide:**")
            for item in missing:
                st.write(f"- {item}")
        st.caption(result.get("honesty", ""))
        return

    if not result.get("code"):
        st.error("Could not generate code. " + (result.get("notes") or ""))
        return

    badge = {
        "real_station": ("✅ real station observation", "station_observation"),
        "encoded_real_obs": ("✅ encoded real observations", "station_observation"),
        "synthetic_draft": ("⚠️ synthetic draft (NOT official)", "model_estimate"),
    }.get(mode, (mode, result.get("data_type")))
    st.success(f"{fmt} generated — {badge[0]}")
    st.code(result["code"], language="text")
    st.caption(f"source: {result.get('source')} · data_type: {result.get('data_type')} · real_data: {result.get('real_data')}")
    if result.get("notes"):
        st.info(result["notes"])
    st.caption(result.get("honesty", ""))
    if result.get("decoded"):
        with st.expander("Decoded check (round-trip)"):
            st.json(result["decoded"])


def _render_provenance(weather: dict, current: dict) -> None:
    st.subheader("Data provenance")
    requested_lat = weather.get("requested_latitude")
    requested_lon = weather.get("requested_longitude")
    grid_lat = weather.get("latitude")
    grid_lon = weather.get("longitude")
    provenance = {
        "Provider": weather.get("source", PROVIDER_NAME),
        "Data classification": weather.get("data_type", "model_estimate"),
        "Location (requested)": f"{requested_lat}, {requested_lon}",
        "Location (provider model grid)": f"{grid_lat}, {grid_lon}",
        "Elevation (m)": weather.get("elevation_m"),
        "Timezone": weather.get("timezone"),
        "Timezone abbreviation": weather.get("timezone_abbreviation"),
        "UTC offset (seconds)": weather.get("utc_offset_seconds"),
        "Retrieved at (UTC)": weather.get("retrieved_at"),
        "Current data timestamp": current.get("time"),
        "Provider generation time (ms)": weather.get("generationtime_ms"),
    }
    st.dataframe(pd.DataFrame([{"Field": k, "Value": _cell(v)} for k, v in provenance.items()]),
                 width="stretch", hide_index=True)

    cols = st.columns(3)
    with cols[0]:
        with st.expander("Units (current)"):
            st.json(weather.get("current_units", {}))
    with cols[1]:
        with st.expander("Units (hourly)"):
            st.json(weather.get("hourly_units", {}))
    with cols[2]:
        with st.expander("Units (daily)"):
            st.json(weather.get("daily_units", {}))

    st.info(
        "For operational meteorology, distinguish station observations, model analysis, "
        "satellite estimates and numerical weather forecasts."
    )

    # Debug: optional avwx live-station layer (never fatal).
    with st.expander("Debug: live station observation (avwx)"):
        lat = weather.get("requested_latitude", weather.get("latitude"))
        lon = weather.get("requested_longitude", weather.get("longitude"))
        live = safe_live_observation(lat, lon)
        if live is None:
            st.caption("No coordinates available for a station lookup.")
        else:
            st.write(f"Status: {live.get('status')}")
            st.write(f"Source: {live.get('source') or 'avwx (aviationweather.gov)'}")
            st.write(f"Reason: {live.get('reason') or 'No error recorded'}")
            st.write(f"Fetched at: {live.get('fetched_at') or '—'}")
            cache = live.get("cache") or {}
            if cache:
                st.write(
                    f"Cache: hit={cache.get('hit')} · age {cache.get('age_seconds')} s · "
                    f"ttl {cache.get('ttl_seconds')} s"
                )
            station = live.get("station") or {}
            if station:
                st.write(
                    f"Station: {station.get('icao') or '—'} ({station.get('name') or '—'}), "
                    f"{station.get('distance_km')} km away"
                )
            observation = live.get("observation") or {}
            if observation:
                st.write(f"Observed at: {observation.get('observed_at') or '—'}")
                st.write(f"Raw METAR: {observation.get('raw') or 'not returned'}")
            st.write(f"TAF available: {bool(live.get('taf'))}")
        st.caption(
            "This layer is optional: when avwx or the upstream station service is "
            "unavailable the app keeps the model estimate and explains the gap."
        )

    with st.expander("Debug: HTTP request scheduler"):
        stats = scheduler_stats()
        st.write(f"Requests sent this process: {stats['requests']}")
        st.write(f"Rate-limit (429) responses: {stats['rate_limit_responses']}")
        st.write(f"Time spent waiting for a polite slot: {stats['waited_seconds']} s")
        cooldowns = stats.get("active_cooldowns_seconds") or {}
        if cooldowns:
            st.write("Active cool-downs: " + ", ".join(f"{host} {secs}s" for host, secs in cooldowns.items()))
        else:
            st.write("Active cool-downs: none")
        st.caption(
            "All upstream calls share one queue: one request at a time, spaced per host. "
            "A 429 puts that host into a cool-down so later calls wait instead of piling on. "
            "Fallbacks and optional layers therefore run in sequence, not simultaneously."
        )


def _render_trust_panel() -> None:
    """Why this app is trustworthy — honesty, accuracy, provenance, privacy."""
    with st.expander("🛡️ Trust & honesty — why you can rely on this app", expanded=False):
        st.markdown(
            f"""
- **Nothing is fabricated.** On provider failure it shows an error and stops — no invented weather.
- **Model vs observation.** Open-Meteo = **model estimate**; **NASA POWER** = satellite/reanalysis;
  **real station obs** only via **OGIMET (WMO SYNOP)** / **aviationweather.gov METAR, decoded with avwx**
  (nearest airport, with TAF where available). Apparent ≠ measured;
  modelled soil moisture ≠ sensor; atmospheric RH ≠ soil moisture.
- **Provenance shown:** source, classification, model-grid vs requested point, elevation, timezone +
  UTC offset, units, timestamps, retrieval time, **app v{APP_VERSION}**.
- **Accuracy honest:** no guarantee; **cross-check** sources; **transparent thresholds**; advisories
  are **general, not crop-specific**; derived values computed locally, **not** independent obs.
- **Codes honest:** SYNOP/METAR **partial, not full WMO validation**; **synthetic drafts not official**;
  model data never encoded as a real observation; **asks** if no real station.
- **Privacy:** location only to fetch weather, **not stored**, **clearable**; no keys required.
- **Full details:** `docs/TRUST.md`. Verify critical decisions with authoritative local meteorology.
"""
        )


def render_meteorology_workspace(
    current: dict,
    hourly: pd.DataFrame,
    weather: dict,
    rain_analysis: dict,
    rain_threshold: float,
    daily_rain: pd.DataFrame,
    hybrid: dict | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> None:
    """One workspace for forecast intelligence, analysis and reference."""
    st.header("🔬 Forecast & Meteorology Workspace")
    st.write(
        "Everything analytical in one place: rainfall/forecast intelligence, the "
        "meteorologist's parameter and code tools, and the student reference."
    )
    forecast_tab, analysis_tab, reference_tab = st.tabs([
        "🌧️ Forecast Intelligence",
        "🔬 Meteorologist Analysis",
        "📚 Reference & Exercises",
    ])
    with forecast_tab:
        render_forecast_tab(hourly, rain_analysis, rain_threshold, daily_rain, hybrid=hybrid)
    with analysis_tab:
        render_meteorologist_tab(
            current, hourly, weather, hybrid=hybrid,
            latitude=latitude, longitude=longitude,
        )
    with reference_tab:
        render_reference_tab()


def render_3d_map_tab(
    latitude: float,
    longitude: float,
    selected_location: str,
    weather: dict | None = None,
) -> None:
    """Real interactive 3D map from public sources (MapLibre + OSM + DEM)."""
    st.header("🗺️ Real 3D map — public source, no key")
    st.caption(
        "Terrain + your location. **Not** measured weather. Sources are public + keyless."
    )
    if latitude is None or longitude is None:
        st.info("No coordinates available.")
        return

    c1, c2, c3 = st.columns(3)
    with c1:
        exaggeration = st.slider("Terrain exaggeration", 0.0, 3.0, 1.4, 0.1, key="map3d_exag")
    with c2:
        pitch = st.slider("Tilt (pitch)", 0.0, 80.0, 60.0, 1.0, key="map3d_pitch")
    with c3:
        zoom = st.slider("Zoom", 2.0, 18.0, 12.0, 0.5, key="map3d_zoom")

    show_terrain = st.checkbox("3D terrain", value=True, key="map3d_terrain")
    show_buildings = st.checkbox("3D buildings (OSM)", value=True, key="map3d_buildings")

    if weather:
        elevation = safe_float(weather.get("elevation_m"))
        if elevation is not None:
            st.caption(f"Model elevation at this point: {elevation:.0f} m.")

    render_3d_map(
        float(latitude), float(longitude),
        label=selected_location, zoom=zoom, pitch=pitch,
        terrain_exaggeration=exaggeration,
        show_terrain=show_terrain, show_3d_buildings=show_buildings,
    )


def render_reference_tab() -> None:
    st.write("A compact reference for students. Definitions follow WMO conventions; verify against your course materials.")

    _render_trust_panel()

    st.subheader("WMO weather codes (WW)")
    st.caption("Open-Meteo `weather_code`. Groups below are convenience groupings, not extra codes.")
    codes_df = pd.DataFrame(
        [{"Code": code, "Meaning": meaning} for code, meaning in sorted(WEATHER_CODES.items())]
    )
    st.dataframe(codes_df, width="stretch", hide_index=True)
    with st.expander("Code groups"):
        st.json(WEATHER_CODE_GROUPS)

    st.subheader("Units & conversions")
    st.markdown(
        """
| Quantity | SI / WMO unit | Conversions |
|---|---|---|
| Temperature | °C (SI: K) | K = °C + 273.15; Δ1 °C = Δ1 K |
| Pressure | hPa (= mb) | 1 hPa = 100 Pa = 0.1 kPa; surface vs mean sea level (MSL) |
| Wind speed | m/s (SI); km/h; knots | 1 m/s = 3.6 km/h; 1 knot = 1.852 km/h = 0.5144 m/s |
| Wind direction | degrees clockwise FROM north | meteorological convention; 360°=N, dd in SYNOP tens of degrees, 36=360° |
| Precipitation | mm (= kg m⁻²) | 1 mm over 1 m² = 1 L = 1 kg water |
| Relative humidity | % | 100·e_a/e_s(T); not a water-content measure by itself |
| Soil moisture | m³ m⁻³ (volumetric) | 0 = dry; ~0.5 saturated; not equal to atmospheric RH |
| Cloud amount | oktas (0–8) | eighths of sky; 0 clear, 8 overcast, 9 obscured |
"""
    )

    st.subheader("Key concepts")
    st.markdown(
        """
- **Model estimate vs observation.** Open-Meteo returns numerical-weather-prediction/reanalysis output,
  not automatic weather-station observations. This app never relabels it as measured data and never invents values.
- **Grid cell vs point.** The provider snaps your requested coordinates to its model grid; returned
  latitude/longitude/elevation may differ slightly from your input.
- **Relative humidity** depends on temperature; **dew point** is conserved in unsaturated adiabatic change.
  **Dew-point deficit** T − T_d → 0 at saturation. **Vapour pressure deficit** VPD = e_s − e_a drives evapotranspiration.
- **Apparent temperature** adjusts air temperature for wind/humidity (feels-like); it is not the measured temperature.
- **Surface pressure** is at station elevation; **mean sea-level pressure (MSL)** is reduced to sea level for synoptic mapping.
- **Beaufort scale** (WMO) maps wind speed to sea/ground effects; thresholds are in m/s.
- **SYNOP (FM-12)** land surface synoptic code; this app emits a *partial* core sequence, not an operational report.
- **Synoptic hours** are typically 00/06/12/18 UTC; all times here are shown in the location's local timezone
  unless marked UTC.
- **Rainfall rate** classes (hourly mm): Light < 2.5, Moderate 2.5–7.5, Heavy 7.5–50, Violent ≥ 50.
- **A 'rain hour'** here is an hourly timestep with accumulation ≥ your threshold (not measured wet hours on the ground).
"""
    )

    st.subheader("Suggested student exercises")
    st.markdown(
        """
1. Compare **T − T_d** and provider RH; recompute RH from T & T_d and check consistency.
2. Track **VPD** and **virtual temperature** through a diurnal cycle; explain the physics.
3. Verify **surface pressure** vs **MSL pressure** against the station elevation shown in provenance.
4. Read the **Beaufort** level from wind speed and relate it to the description.
5. Generate a **partial SYNOP**, decode each group, then list which mandatory groups are missing.
6. Compare a **model forecast** here with an official **station observation**; discuss grid vs point.
"""
    )

    st.info(MODEL_ESTIMATE_NOTE)


def _kelvin(temp_c: Any) -> float | None:
    value = safe_float(temp_c)
    return None if value is None else round(value + 273.15, 2)


# ====================================================================
# App assembly
# ====================================================================
def _clock(value: Any) -> str | None:
    if not value:
        return None
    s = str(value)
    if "T" in s:
        return s.split("T")[-1][:5]
    if " " in s:
        return s.split(" ")[-1][:5]
    return s


def render_app() -> None:
    st.set_page_config(page_title=f"{APP_NAME} · {APP_TAGLINE}", page_icon="🌦️", layout="wide", initial_sidebar_state="expanded")

    # Progressive Web App: manifest + icons + service worker.
    inject_pwa()

    # Friendly, lovable touch (once per session).
    if "welcomed" not in st.session_state:
        st.toast(f"Welcome to {APP_NAME} 🌤️ — honest, model-estimate weather.", icon="🌦️")
        st.session_state["welcomed"] = True

    sidebar = render_sidebar()
    render_header(sidebar["selected_location"], sidebar["latitude"], sidebar["longitude"])

    with st.spinner("Retrieving meteorological data..."):
        weather = cached_weather(sidebar["latitude"], sidebar["longitude"], sidebar["forecast_days"])

    if weather["status"] != "success":
        inject_css(scene=SCENE_UNKNOWN)
        st.error("Weather data is currently unavailable.")
        st.warning(weather.get("reason", "Unknown error"))
        st.info("Check your internet connection and refresh the application. No substitute weather values have been generated.")
        st.stop()

    current = weather["current"]
    hourly = weather["hourly"]
    daily_frame = weather.get("daily_frame", pd.DataFrame())

    rain_analysis = analyze_rainfall(hourly, sidebar["rain_threshold"])

    # OPHION hybrid: multi-model + climatology + optional ML + live station nudge.
    with st.spinner("Building the OPHION corrected forecast..."):
        hybrid = cached_hybrid(
            sidebar["latitude"], sidebar["longitude"], sidebar["forecast_days"]
        )

    # Weather-conditional background: clear / cloudy / rain / storm / snow / fog.
    scene = scene_for_weather(current, rain_analysis, hourly)
    inject_css(scene=scene)
    st.caption(f"🎬 Background scene: **{scene_label(scene)}** (matches current + forecast conditions).")

    # Data status
    cols = st.columns(3)
    with cols[0]:
        st.success("Weather provider connected")
    with cols[1]:
        st.info(f"Source: {weather.get('source', PROVIDER_NAME)}")
    with cols[2]:
        st.warning("Current conditions are model estimates")
    st.caption(
        f"Provider timestamp: {current.get('time', 'Unavailable')} | "
        f"Timezone: {weather.get('timezone') or 'Unknown'} | "
        f"Retrieved: {weather.get('retrieved_at')}"
    )

    # Debug: provider / fallback / error detail for the current location.
    if weather.get("status") != "success" or weather.get("fallback"):
        with st.expander("Debug: weather provider status"):
            st.write(f"Status: {weather.get('status')}")
            st.write(f"Source: {weather.get('source')}")
            st.write(f"Fallback: {bool(weather.get('fallback'))}")
            st.write(f"Reason: {weather.get('reason') or 'No error recorded'}")
            st.write(f"Retrieved: {weather.get('retrieved_at')}")
            st.write(f"Requested coordinates: {sidebar['latitude']}, {sidebar['longitude']}")
            st.caption(
                "The primary source is Open-Meteo; the fallback is the Open-Meteo "
                "multi-model ensemble (full hourly/daily series). "
                "A fallback means the primary could not serve this location and current "
                "conditions come from the ensemble (full series available there)."
            )

    # Real-weather-app: current hero + hourly strip + daily forecast.
    hilo = None
    sunrise = sunset = None
    if not daily_frame.empty:
        first = daily_frame.iloc[0]
        hilo = (safe_float(first.get("temperature_2m_max")), safe_float(first.get("temperature_2m_min")))
        sunrise = _clock(first.get("sunrise"))
        sunset = _clock(first.get("sunset"))

    display_current_weather(
        current,
        location_name=sidebar["selected_location"],
        hilo=hilo,
        sunrise=sunrise,
        sunset=sunset,
        provider_tz=weather.get("timezone"),
        current_time=current.get("time"),
        source=sidebar.get("rt_source"),
        accuracy=sidebar.get("rt_accuracy"),
    )
    render_hybrid_banner(hybrid)
    render_hourly_strip(hourly, hours=24)
    render_daily_forecast(daily_frame)

    # Truthful sarcasm + umbrella verdict for the current+forecast data.
    _render_vibes(scene, current, rain_analysis, hourly)

    st.divider()

    daily_rain = create_daily_rainfall(hourly)

    # Lazy tabs: only the selected tab's body runs. On a slow/constrained host
    # this avoids building every chart and dataframe on the first page load.
    farmer_tab, public_tab, meteo_tab, map3d_tab = st.tabs(
        [
            "🌱 Farmer Workspace",
            "🌤️ Everyday Weather",
            "🔬 Forecast & Meteorology",
            "🗺️ 3D Map",
        ],
        key="main_workspace_tabs",
        on_change="rerun",
    )

    with farmer_tab:
        if farmer_tab.open:
            render_farmer_tab(
                weather, current, hourly, daily_frame, rain_analysis, daily_rain,
                sidebar["selected_location"], sidebar["latitude"], sidebar["longitude"],
                rain_threshold=sidebar["rain_threshold"], hybrid=hybrid,
            )
    with public_tab:
        if public_tab.open:
            render_everyday_tab(
                current, daily_frame, sidebar["selected_location"],
                hourly=hourly, hybrid=hybrid, rain_threshold=sidebar["rain_threshold"],
                latitude=sidebar["latitude"], longitude=sidebar["longitude"],
            )
    with meteo_tab:
        if meteo_tab.open:
            render_meteorology_workspace(
                current, hourly, weather, rain_analysis,
                sidebar["rain_threshold"], daily_rain, hybrid=hybrid,
                latitude=sidebar["latitude"], longitude=sidebar["longitude"],
            )
    with map3d_tab:
        if map3d_tab.open:
            render_3d_map_tab(
                sidebar["latitude"], sidebar["longitude"],
                sidebar["selected_location"], weather,
            )

    st.divider()
    st.markdown(
        f"""
        <div style="text-align:center; padding:15px;">
            <h4>{APP_NAME}</h4>
            <p class="muted">{APP_FOOTER}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
