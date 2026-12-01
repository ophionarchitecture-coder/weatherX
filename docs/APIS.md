# Weather & farming data APIs

"More accurate" honestly: **no single API is guaranteed accurate.** Accuracy comes
from **(a) real observations**, **(b) a good model**, **(c) cross-checking two
independent sources**, and **(d) honest provenance** — which this app does. Data
quality varies by region/time/variable; **always verify against authoritative
local meteorology / field checks.**

This project currently **wires in** (no API keys, verified working here):

| Source | What | Key? | Kind | In app |
|---|---|---|---|---|
| **Open-Meteo** | current + hourly + daily forecast; soil moisture/temp; **FAO-56 ET₀**; **shortwave radiation**; **VPD**; deeper soil layers; `pressure_msl`; also archive | no | model estimate | ✅ core (`weatherx.provider`) |
| **NASA POWER** | agroclimatology (`community=AG`): temp, precip, RH, wind, solar, dew, soil wetness; daily | no | satellite/reanalysis estimate | ✅ cross-check (`weatherx.nasa_power`) |
| **OGIMET** | real **SYNOP** from global WMO stations | no | **station observation** | ✅ real SYNOP (`weatherx.ogimet`) + decode |
| **U.S. NWS** (`tgftp`) | real **METAR** | no | **station observation** | ✅ real METAR (`weatherx.metar`) + re-encode |

## Generate code for a location
`weatherx.generate` builds **METAR + SYNOP for any location**, preferring
**real station data**, then encoded **real obs**, then a **clearly-labelled
synthetic draft**, and **asks** for missing inputs if no real station. See app.

## 3D map tiles (public, keyless)
`weatherx.maps3d` renders **MapLibre GL JS** in a Streamlit iframe:

| Layer | Public source | Key? | Kind |
|---|---|---|---|
| Vector style | **OpenFreeMap** *Liberty* (OpenStreetMap data) | no | map tiles |
| 3D terrain | **AWS Terrarium** elevation tiles (`raster-dem`) | no | DEM |
| 3D buildings | OSM `building` layer from the vector style | no | map data |

The map shows **terrain + the selected location**, not measured weather. It
needs **internet + WebGL**; public tile services can change or rate-limit.

## Agrometeorology in the app
`weatherx.agro` is **rule-based and transparent**:

- crop database + indicative planting windows by broad climate zone;
- crop score = planting window (35) + temperature (30) + soil water/rain (20) + pH (15);
- **soil test mode** uses farmer-supplied pH/N/P/K/organic matter/texture;
- **automatic mode** uses only modelled soil moisture/temperature, forecast rain and
  NASA POWER wetness — **never invents soil chemistry**;
- ET₀/water balance, GDD, leaf-wetness proxy, heat-stress hours, dry spells, crop
  calendar and 14-day field timeline.

## Other APIs you can connect (not wired; key or network required)

### Weather
- **MET Norway (met.no)** — `locationforecast/2.0`; no key; **requires a valid
  `User-Agent` with contact**; **blocked (403) in this environment**; model. 
- **OpenWeatherMap** — current/forecast/one-call/air-quality; **API key**.
- **WeatherAPI.com** — current/forecast/history; **API key**.
- **Tomorrow.io** — hyperlocal + nowcast; **API key**.
- **AccuWeather** — current/forecast; **API key**.
- **Visual Crossing** — historical + forecast; **API key**.
- **Weatherstack** — current; **API key**.
- **Meteostat** — **real station** history/recent; free tier + **API key**;
  also a `meteostat` Python package. Great for **real observations + verification**.
- **NOAA NCEI** — global historical climate data; basic access no key.
- **Open-Meteo Historical/Archive + Ensemble + Climate** — no key; **model** (wired
  into the OPHION corrected forecast: **ensemble**, **archive reanalysis
  climatology**, **historical-forecast** MOS training pairs, **pressure-level /
  convective diagnostics**).
- **ECMWF / Copernicus Climate Data Store** — reanalysis (ERA5); registration.
- **HERE Weather**, **Google Weather**, **Apple WeatherKit**, **Mapbox**, **Xweather** — key.
- **WorldWeatherOnline**, **Stormglass**, **Climacell** (Tomorrow.io) — key.

### Farming / agroclimatology / soil
- **NASA POWER (`community=AG`)** — wired; agroclim + **soil wetness (GWETTOP/GWETROOT)**.
- **Open-Meteo** — modelled **soil moisture 0–7 cm + soil temperature** (already used).
- **SoilGrids (ISRIC)** — global **soil properties** (clay/sand/silt, pH, SOC, bulk
  density, CEC, water retention); no key; **currently returning 500 here**.
- **USDA NRCS SSURGO / SDA** — US soil survey; no key.
- **USDA NASS** — US agricultural statistics; **API key**.
- **USDA NRCS Web Soil Survey**, **iSDAsoil**, **Sentinel Hub / Copernicus**
  satellite (soil/vegetation, NDVI) — key/registration.
- **FAO FAOSTAT**, **FAO AQUASTAT**, **FAO GAEZ** — agricultural data.
- **Copernicus Sentinel-2** NDVI, **NASA MODIS/VIIRS** vegetation — satellite.
- **OpenET** (US evapotranspiration), **FarmShots**, **Climate FieldView** — key.

## How to add another provider
1. Create `weatherx/<provider>.py` returning `{"status": ..., "data_type": ...,
   "source": ...}`; **never** fabricate; **label** model vs observation vs
   reanalysis; keep `safe_float` + timeouts + error handling.
2. Add a `_render_*` panel in `weatherx/ui.py` + tests in `tests/`.
3. **Cross-check** against an existing source for accuracy; show **provenance**.

## Honesty
Open-Meteo / NASA POWER are **estimates**, not station observations. OGIMET/NWS
are **real station** reports. Generated **SYNOP/METAR** here is **partial**, and
**synthetic drafts are not official observations.** External keyed services
aren't wired (keys are yours to provide) and aren't guaranteed available.
