# Why OPHION METEO is trustworthy

This app is built around **honesty**, **accuracy**, **provenance**, and **privacy**.
The following is exactly what it does and does not claim. **When in doubt, verify
with an authoritative local meteorological service / field check.**

## 1. Never fabricates data
- If the provider is unreachable or returns nothing, it shows an **error** and
  **stops** — it **never invents** substitute weather. `fetch_weather` returns
  `status="unavailable"`; no placeholder/fallback values are generated.
- A separate **legacy backup** file *does* silently fall back to invented values;
  it is **not** the app. Use `app.py`.

## 2. Model vs observation — clearly distinguished
- **Open-Meteo** output is a **numerical-weather-prediction / reanalysis model
  estimate**, `data_type="model_estimate"`, **not** automatic station observations.
- **Apparent temperature is not** measured temperature; **modelled soil moisture
  is not** a physical sensor; **atmospheric RH is not** soil moisture.
- **Real station observations** come only from **OGIMET (real WMO SYNOP)** and
  **U.S. NWS (real METAR)**, `data_type="station_observation"`.
- **NASA POWER** is `satellite_reanalysis_estimate`, not a station observation.
- **"Meteorological code" generation** is **partial**; **synthetic drafts** are
  clearly labelled **not official**; **model data is never encoded as a real
  observation**; SYNOP needs a verified **WMO id**, METAR a verified **ICAO id**
  + real obs; **if no real station, it asks.**

## 3. Provenance is shown
Provider, data classification, source, requested vs provider **model-grid** point,
**elevation**, **timezone + abbreviation + UTC offset**, **current/hourly/daily
units**, provider timestamp, **retrieval time (UTC)**, app version, provider
generation time. See the **Forecast & Meteorology → Meteorologist Analysis → Data
provenance** panel.

## 4. Accuracy is honest
- No claim of guaranteed accuracy. **Cross-check** Open-Meteo against
  **NASA POWER** and real **METAR/SYNOP**.
- Agricultural advisories are **general, transparent, threshold-based indicators**
  (thresholds shown), **not crop-specific prescriptions**; irrigation/frost/
  disease decisions need field checks, crop, stage, soil, water.
- Derived thermodynamics are **computed locally from model data** for study; they
  are **not independent observations**; formulas + units are shown.
- **SYNOP/METAR decoding is partial, not full WMO validation**; `ww` (WMO 4677)
  not fully decoded; not operational. **SYNOP output is a partial core sequence.**
- **Rain hour** = hourly timestep ≥ your threshold; onset/cessation aren't one
  continuous event; precip probability is a model probability, not certainty.

## 5. Agrometeorology is explicit about what it does not know
- **Soil test mode** uses the farmer's supplied pH, organic matter, N, P, K, texture
  and sample depth. The app uses exactly those values; out-of-range inputs are
  **warned about, not silently corrected**.
- **Automatic soil mode** uses only data that exists: modelled soil moisture and
  temperature, forecast rainfall and NASA POWER wetness. **pH, N, P, K, organic
  matter and texture are left blank** — weather models do not measure soil chemistry.
- **Crop scores** are a transparent weighted rule (planting window, temperature,
  soil water/rain, pH). Planting windows and crop thresholds are **generic,
  indicative reference values**, not local prescriptions. A score is **not** a
  guarantee of yield or a recommendation to plant without a field check.
- **ET₀** is the provider's **FAO-56 reference evapotranspiration** (model output).
  **Rain − ET₀ is an atmospheric water-balance indicator**, not a measurement of
  root-zone soil water.
- **GDD, leaf-wetness proxy, heat-stress hours and dry spells** are computed from
  forecast data and labelled as estimates; they are not sensor readings.

## 6. The 3D map is a map, not weather data
- The **🗺️ 3D Map** uses public, keyless sources: **OpenFreeMap/OpenStreetMap**
  vector tiles, **AWS Terrarium** elevation tiles for 3D terrain, and OSM building
  data. It shows **terrain and the selected location**, **not** measured weather.
- It requires **internet + WebGL**. Public tile services can change or rate-limit;
  CDN versions can drift. It is not a source of meteorological observations.

## 7. Transparent reasoning
Every honest caveat is shown in-app; advisory thresholds and code formulas are
visible; nothing is hidden.

## 8. Real-time location privacy
- Browser geolocation requires **explicit user permission** + secure context;
  **IP-based** location is **approximate (city-level)** and only from your
  **public IP**; location is used **only** to fetch weather for that point; it is
  **not stored** (Streamlit session only) and **not sent** anywhere except the
  weather providers you query; **can be cleared**. **Can't verify GPS headless.**
- No API keys are required for wired sources; keyed providers use **your** keys.

## 9. Accessibility & honesty of interface
Readable contrast, scalable text, keyboard-operable Streamlit controls, no
fabricated numbers, clear units + sources. (Not a formal WCAG audit.)

## 10. PWA note
PWA adds installability + a best-effort offline shell; **live weather always
fetches fresh**; offline can't conjure data; **stock Streamlit scopes the service
worker to `/app/static/`**, so full offline of a live app isn't guaranteed.

## 11. Hard limits
It is a **prototype**, not operational meteorology, not a station, not for
life-critical/legal/financial/operational decisions; provider terms + rate limits
apply; weather can't be perfectly predicted. **Verify with authoritative local
meteorological services.**

## 12. The OPHION Corrected Forecast (hybrid engine)
- The forecast shown is the **OPHION Corrected Forecast**: multi-model ensemble
  baseline + reanalysis climatology bias correction + **optional** local MOS
  calibration + **real-time** nearest-station (METAR) residual nudging
  (`residual * exp(-h/3)`, bounded).
- **Every layer is optional and defensive**: if a source fails, the app falls back
  to what it has, labels the provenance badge honestly, and never invents values.
- The **provenance badge** states what actually contributed, e.g.
  `Live Station Nudged · Multi-Model`.
- **ML calibration is on-demand**: a local model can be trained per location
  (archived model-vs-truth pairs) and cached in `data/models/`; it is auto-applied
  when cached, otherwise the ensemble + climatology + nudging path is used.
- **Verification**: forecast-vs-actual pairs are recorded in
  `data/ophion_history.db` and scored (MAE/RMSE) for a live scoreboard; no
  performance claim is made without data.
