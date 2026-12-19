# OPHION METEO

**Weather intelligence, decoded for humans and professionals.**

**Weather intelligence prototype** built with Streamlit, powered by the free
[Open-Meteo](https://open-meteo.com) API (no API key; internet required).

It re-presents **model-derived** weather across three workspaces plus a **real 3D
map**, with transparent, honest labeling, and a **meteorological-code lab** that can
**show, encode, and decode** coded meteorological messages on **real data**.
**Nothing is fabricated.**

Audience: general users, agriculture, and **meteorology students**.

---

## Run

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open **http://localhost:8501**.

> Use **`python -m streamlit`**, not bare `streamlit`: if `streamlit` isn't on your
> PATH you'll get *"not recognized"*, but `python -m streamlit` runs the installed
> module. (A `streamlit run app.py` console command also works when `streamlit.exe`
> is on PATH.) Install with `python -m pip`, not bare `pip`, to target this Python.

**Requirements:** Python ≥ 3.10, **internet** (Open-Meteo + NWS + geolocation
services), **no API keys**. Tested on Python 3.13, Streamlit 1.67, pandas 3.x.
Stop with `Ctrl+C`. **🔄 Refresh weather** clears the 10-minute cache and re-fetches.
A floating **— Minimize** button (bottom-right) collapses the whole app into a
small **🌦️ OPHION METEO** pill; click the pill to restore it. The choice is
remembered in your browser.

### Fresh shell, one line
```powershell
python -m pip install -r requirements.txt; python -m streamlit run app.py
```

---

## OPHION v2.0.0 — the corrected forecast engine (dual-layer)

**v2.0.0** upgrades OPHION METEO into a **dual-level, self-calibrating weather
intelligence platform**:

- **Everyday layer** (plain English, no jargon):
  - Plain-English comfort cards ("bone dry", "crisp & dry", "humid & sticky",
    "tropical sauna" — plus dew-point detail and fog/fog-risk notes).
  - **Status pills** for comfort level, VPD, wind (with compass) and 3-hour
    pressure tendency.
  - **⏰ Best window today** — best 3-hour windows for outdoor time, drying /
    errands and travel, from rain risk, temperature, humidity and wind.
  - **🧭 Why is this happening?** — sourced weather story (wind, moisture,
    pressure tendency, CAPE).
  - **📜 This day in history** — today's forecast vs the multi-year reanalysis
    normal for that calendar date (high/low/precip anomalies, percentile, past years).
- **Meteorologist layer** (clean, high-density, no humour):
  - **Convective & synoptic diagnostics**: CAPE, CIN, lifted index, boundary-layer
    height, wet-bulb temperature, 850/500 hPa temperature + wind, 500 hPa geopotential.
  - **MetPy comfort indices**: dew point, wet-bulb, heat index, apparent temperature,
    wind chill, mixing ratio, vapour pressure and VPD — computed locally with
    **MetPy** and clearly separated from model inputs.
  - **Nearest live station (METAR / TAF)**: real airport observations decoded with
    **avwx**, with cache/status diagnostics and graceful "unavailable" messaging.
  - **Model comparison & verification**: **OPHION Hybrid Corrected** vs
    **ECMWF IFS / NOAA GFS / DWD ICON** ensemble series, ensemble spread band, live
    nearest-station (METAR) comparison, rolling **MAE/RMSE verification scoreboard**.
  - Interactive **Plotly** charts: hourly rain bars + cumulative line + ensemble
    min–max band; multi-model temperature spread + hybrid overlay.
- **Hybrid forecast engine** (`forecast_engine/`):
  - **Multi-model ensemble** (ECMWF `ifs025`, GFS `seamless`, ICON `seamless`) → baseline.
  - **Reanalysis climatology** bias correction (10–30 year daily normal).
  - **Optional local MOS model** (scikit-learn `HistGradientBoostingRegressor` +
    `Ridge` fallback; cached per location in `data/models/`, trained on archived
    model-vs-truth pairs cached in `data/cache/`).
  - **Real-time residual nudging** from the nearest live METAR
    (`residual * exp(-h/3)`, bounded ±8 K, applied over the next 6 hours). If the
    primary station feed fails, an **avwx**-decoded METAR for the nearest reporting
    airport is used as a last-resort fallback.
  - **Provenance badge** reflecting what actually contributed:
    `Live Station Nudged · Multi-Model`, `Live Station Nudged · ML-Calibrated`,
    `ML-Calibrated · Multi-Model`, `Multi-Model Ensemble`, `Single-Model Baseline`.
  - **Persistence**: forecast runs + observations + verification stats in
    `data/ophion_history.db` (SQLite); live MAE/RMSE scoreboard.
- **What-If** (Farmer Workspace): rain-hour threshold slider (0–5 mm/h) + crop
  disease sensitivity (Low/Medium/High) driving spray-window / fungal-risk outlook.

Run with `python -m streamlit run app.py`; tests `python -m pytest`.

---

## How it works (plain)

1. **Pick a location** — preset city, **custom lat/lon**, or **real-time location**.
2. **`weatherx.provider.fetch_weather`** sends one request to **Open-Meteo** and
   returns **current + hourly + daily** model data; it validates it into a clean
   DataFrame and **never invents substitute values** (on failure the app shows an
   error and stops). Cached 10 minutes.
3. **Pure functions** compute rainfall, advisories, derived thermodynamics, wind
   (Beaufort/compass), meteorological codes. **No model data is relabelled as
   station observation.**
4. **Streamlit UI** renders metrics, charts, tables, CSV, and the code lab, with
   honest captions and a built-in reference.

### Tabs
- **🌱 Farmer Workspace** — precise field location + GPS accuracy, **soil-test input or
  automatic model data**, **what you can plant now** (crop ranking), indicative **crop
  calendar / Gantt timeline**, **ET₀ + water balance**, GDD, heat/leaf-wetness/dry-spell
  indicators, 14-day field timeline, advisories and NASA POWER context.
- **🌤️ Everyday Weather** — plain report + daily outlook + CSV.
- **🔬 Forecast & Meteorology** — one workspace with three sub-tabs:
  - **Forecast Intelligence** — hourly rainfall timing/accumulation/probability,
    onset/cessation, period stats, charts, tables, CSV.
  - **Meteorologist Analysis** — parameters, **derived thermodynamics**, wind
    conventions + **Beaufort**, provenance, **SYNOP** helper, **Meteorological code lab**.
  - **Reference & Exercises** — WMO weather-code table, unit conversions, concepts,
    student exercises.
- **🗺️ 3D Map** — real interactive **MapLibre GL JS** map: OpenFreeMap/OSM vector
  tiles, **AWS Terrarium 3D terrain**, OSM **3D buildings**, no API key. Shows terrain
  + your location, **not** measured weather. Needs internet + WebGL.

### Agrometeorology honesty
The Farmer Workspace never pretends to know a field it has not measured:

- **Soil test mode** uses the farmer's pH, organic matter, N, P, K, texture and depth.
- **Automatic mode** uses only what actually exists: modelled soil moisture/temperature,
  forecast rainfall and NASA POWER wetness. **pH, N, P, K, organic matter and texture
  are left blank** — weather models do not measure soil chemistry.
- **Crop scores** are transparent (35 planting window · 30 temperature · 20 soil water ·
  15 pH) and generic; planting windows are indicative, not local prescriptions.
- **ET₀** is the provider's FAO-56 reference evapotranspiration (model output).
  Rain − ET₀ is an atmospheric water-balance indicator, **not** a soil-water measurement.
- **GDD, leaf wetness and dry spells** are computed from forecast data and labelled as
  estimates.

---

## Meteorological codes (show + encode + decode, real data)

**🔬 Forecast & Meteorology → Meteorologist Analysis → Meteorological code lab.**

- **SYNOP (FM-12):** **encode** observations → `AAXX YYGGiw IIiii Nddff 1snTTT 2snTdTdTd`
  (+ breakdown); **decode** real SYNOP. `weatherx.synop.encode_synop_core` /
  `decode_synop` / `synop_breakdown`. **Partial**; honestly labelled; not operational.
- **METAR (FM-15):** **encode**; **decode**; **fetch & decode LIVE real METAR** from
  U.S. NWS; **real-data round trip** (real → re-encode → re-decode).
  `weatherx.metar.encode_metar` / `decode_metar` / `fetch_live_metar`. **Partial** decode.
- **WMO weather codes (WW):** shown + full table; `describe_weather_code` +
  `encode_weather_code` (`weatherx.meteorology`).
- **Generate METAR + SYNOP for THIS location** (`weatherx.generate`):
  **real station first** (live METAR / real SYNOP via OGIMET), then encoded **real
  obs**, then a **clearly-labelled synthetic draft** from model data, and **asks**
  what's missing if there's **no real station**. Never presents model as official.

**Honest limits:** Open-Meteo is a **model estimate**, not a station observation;
SYNOP **encoding** uses *your entered real observations* (not auto-encoded model
data); SYNOP output is **not** a complete WMO report; decoding is **partial, not
full WMO validation**; `ww` uses WMO 4677 but isn't fully decoded.

---

## Locations
Curated presets + **every African location with an airport** — **699** real
airports across **52** countries (`weatherx/data/africa_airports.json`, sourced
from **OpenFlights**, ICAO/IATA + lat/lon; `type=airport`, has a code; rebuildable).
**708** total in `LOCATIONS`. Searchable selector; **custom coordinates** +
**real-time location**. African **ICAO** enables real **METAR** (where available)
+ WMO-id lookups. 

## Real-time location

Sidebar → **📍 Real-time location**:

- **📍 Use my current location** — browser **Geolocation API** (`navigator.geolocation`).
- **🌐 Use my IP location (approx.)** — fallback via public IP; city-level; **unavailable on localhost**.
- **🧹 Clear real-time location** — revert to preset/custom.
- Precedence: real-time → custom coordinates → preset.

**Caveats (honest):** needs **browser permission** + a **secure context (HTTPS, or
localhost)**; **Streamlit sandboxes custom-component iframes**, so we call
`window.parent.navigator.geolocation`, but **GPS can still be blocked** → use the
IP fallback or enter coordinates. **I cannot verify GPS in a headless environment.**
IP needs internet + a public IP. Location accuracy ≠ meteorological accuracy; data
remains a **model estimate**. See `weatherx/geo.py` + `weatherx/geo_component/`.

---

## Weather & farming data APIs / accuracy
See **[docs/APIS.md](docs/APIS.md)**. Wired in (no key, verified): **Open-Meteo**
(model + soil + `pressure_msl`), **NASA POWER** agroclimatology (`AG`, second
source to **cross-check accuracy**), **OGIMET** real SYNOP, **aviationweather.gov**
real METAR/TAF (decoded with **avwx**). Wired meteorological calculations use
**MetPy**. All upstream HTTP calls pass through one process-wide queue: **one
request at a time**, spaced per host, with a shared cool-down after a 429.
Listed for adding: met.no, OpenWeatherMap, WeatherAPI, Tomorrow.io, AccuWeather,
Visual Crossing, Weatherstack, Meteostat, NOAA NCEI, Copernicus/ECMWF, **SoilGrids
(ISRIC)**, **USDA NRCS SSURGO**, **USDA NASS**, **FAO**, satellite (Sentinel),
**OpenET**… **No single source is guaranteed accurate** — cross-check + real
observations + honest provenance.

## Project structure

```
app.py                  thin Streamlit entry point
weatherx/
  config.py             app identity, provider, locations
  provider.py           Open-Meteo fetch + validation/normalisation   (pure)
  meteorology.py        WMO codes, conversions, wind, thermodynamics, Beaufort (pure)
  rainfall.py           rainfall analysis + period statistics         (pure)
  advisory.py           agricultural advisory engine                  (pure)
  synop.py              partial SYNOP (FM-12) encode + decode         (pure)
  metar.py              METAR (FM-15) encode + decode + live fetch    (pure)
  meto_calc.py          MetPy-derived indices (dew point, wet bulb, heat…) (pure)
  avwx_obs.py           nearest-airport METAR/TAF via avwx (cached, defensive)
  net.py                one-at-a-time HTTP gate: spacing + 429 cool-down     (pure)
  generate.py           generate METAR/SYNOP for a location (+ask)     (pure logic + live)
  ogimet.py             real SYNOP from global WMO stations (OGIMET)
  nasa_power.py         NASA POWER agroclimatology (2nd source, AG)
  geo.py                real-time location (browser GPS + IP fallback)
  geo_component/        tiny custom Streamlit component (GPS button)
  ui.py                 Streamlit rendering
forecast_engine/
  data_fetcher.py       multi-model ensemble / climatology / METAR / training ingestion
  calibrator.py         MOS training (scikit-learn) + residual nudging + climatology offset
  storage.py            SQLite forecast-history + verification scoreboard
  narrator.py           plain-English translators, best windows, weather story
  charts.py             interactive Plotly figures (optional)
  pipeline.py           OPHION hybrid forecast build + provenance + scoreboard
tests/                  pytest suite for the pure package
data/                   runtime artifacts (cache, models, history db, samples)
docs/APIS.md            weather & farming data API catalog + accuracy notes
.streamlit/config.toml  LIGHT real-weather theme + server
pyproject.toml          metadata + pytest config
requirements.txt        runtime deps
app_backup_*.py         legacy snapshot (NOT current app; see note inside)
data/open_meteo.py      standalone helper (not used by app.py)
```

**All non-UI logic is in pure functions** (no Streamlit, no network) → easy to read,
reuse, and test.

**Real-weather-app UI/UX** (`weatherx/icons.py`, reworked `weatherx/ui.py`):
glanceable **current-conditions hero** (big temp, weather icon, feels-like, H/L,
chips, timezone/day-night, provenance), **24-hour hourly strip** (icon + temp +
precip %), **daily forecast list** (Today/Tomorrow, icon, pop, mm, H/L), a
**detailed metric grid** (incl. **UV**, **visibility**, **sunrise/sunset**,
**surface + sea-level pressure**, **gusts**, **snowfall**, wind FROM + arrow,
dew point), **WMO-code→emoji icons**, responsive `auto-fit` grids, scrollable
hourly, smooth/lifelike CSS, all honest **model-estimate** labeling + the
existing workspaces + reference. Now also pulls `visibility`, `uv_index`, `is_day`,
`snowfall`, `weather_code`, `sunrise`, `sunset`. 

**Cleaner, polished CSS:** a full professional dark **glassmorphism theme** in
**`weatherx/assets/app.css`** — Inter font, transparent Streamlit containers,
hidden chrome, responsive `auto-fit` grids, rounded **glass metric cards**,
styled **tabs/buttons/inputs/alerts/forms/expanders/dataframes**, custom
scrollbars, `!important` overrides, smooth **`@keyframes`** (fade-in, hero,
hover-lift), `@import`, CSS variables. (Inline `CSS` kept as fallback.) 

**Background & "lifelike" polish:** a **background image** under a dark readability
overlay; smooth transitions, hover lift, animated hero gradient, gentle fade-in,
blurred metric/alert cards. **Your images are used** — `weatherx/assets/background.jpg`
+ `background_alt.jpg` were added from `Downloads/` (default `background.*`, inlined
as a data URI; also checks `static/`; accepts `.svg/.png/.jpg/.jpeg/.webp/.gif`).

**Weather-conditional background ("if it will rain, show the raining pic, and so
on"):** `weatherx.scene.scene_for_weather` reads **current + forecast** data and
picks a scene — **clear / cloudy / rain / storm / snow / fog**. It uses
`weather_<scene>.*` (falling back to `background_<scene>.*`, then `background.*`).
Bundled `weather_*.svg` scenes are included. **Add your own `weather_rain.jpg`
(etc.) in `weatherx/assets/`** to override. `rain` triggers on rain now, total
forecast rain, max probability ≥50, or any upcoming hourly rain; storm > snow >
fog > rain > cloudy > clear.

> **Note:** this model **can't view image files**, so I can't tell which of your
> attached images shows rain vs. sun; the conditional uses my own per-condition
> scenes + your default background. Rename your images to `weather_rain.*`,
> `weather_clear.*`, etc. to map them.

---

## Tests

```powershell
python -m pip install pytest
python -m pytest            # or: python -m pip install -e ".[dev]"
```

`tests/` covers thermodynamics, unit conversions, wind/Beaufort, WMO weather-code
round trip, **SYNOP encode/decode + real WMO message**, **METAR encode/decode +
real KJFK**, provider validation, rainfall, advisories, geolocation, generate-for-location,
NASA POWER, OGIMET, **forecast-engine parsing/calibration/storage/narration/charts**
and the offline hybrid pipeline. **78 passing.**
A Streamlit `AppTest` smoke run also renders the full app with **0 exceptions**.

---

## `data/open_meteo.py`
Standalone `fetch_live_weather(lat, lon)` returning current conditions in knots, UTC;
`data_type="model_estimate"`. For reuse; `app.py` uses `weatherx.provider.fetch_weather`.

## Legacy backup
`app_backup_20261126_225337.py` is an older draft. Minimally fixed so it parses/runs,
but it **silently falls back to invented weather** + hard-coded station IDs — **use `app.py`.**

## Trustworthiness & Progressive Web App (PWA)
- **Trustworthy:** see **[docs/TRUST.md](docs/TRUST.md)** + in-app **🛡️ Trust & honesty**.
  Never fabricates data; model vs observation clearly distinguished; full provenance;
  transparent thresholds/formulas; partial-not-official codes; location privacy; honest accuracy.
- **PWA:** `weatherx/pwa.py` + `static/` — `manifest.json`, app icons, service worker
  (`sw.js`), `enableStaticServing`, `display:standalone`, theme/background colors,
  apple/mobile meta; **installable** + best-effort offline shell. Live weather always
  fetches fresh. **Stock Streamlit scopes the SW to `/app/static/`** (root-scope
  offline needs `/sw.js` at root + HTTPS); not guaranteed fully offline. **Honest limit.**
- Lovable: light real-weather theme, icons, micro-interactions, welcome toast, clear copy.

## Students
See **[docs/STUDENTS.md](docs/STUDENTS.md)**. Works for **meteorology students**
(reference, derived quantities, codes, real data) **and** general/farming users.

## Deploy on Render + GitHub
1. **`git init` + commit** (don't commit secrets; `.gitignore` provided).
2. **Push** to GitHub (`git remote add origin … && git push -u origin main`; needs
   your GitHub auth — not done automatically here).
3. **Render → New + → Blueprint → connect repo**; uses **`render.yaml`**:
   `runtime: python`, `python 3.13`, `pip install -r requirements.txt`,
   `streamlit run app.py --server.port=$PORT --server.address=0.0.0.0
   --server.headless=true --server.enableStaticServing=true`, health `/`, free plan.
4. Render serves **HTTPS** → **PWA installable**; `enableStaticServing` serves
   `/app/static`. No API keys for wired sources; app needs internet to Open-Meteo/NWS.
   (Render's own `PORT` is used.)

## Honesty notes
- Model estimate ≠ station observation; apparent temperature ≠ measured; provider
  snaps to its **model grid**; see provenance.
- **SYNOP partial**; **METAR partial**; **no full WMO validation**; not operational.
- Agricultural advisories are **general indicators**, not crop-specific prescriptions.
