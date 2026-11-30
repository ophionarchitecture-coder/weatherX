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
generation time. See the **Meteorologist → Data provenance** panel.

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

## 5. Transparent reasoning
Every honest caveat is shown in-app; advisory thresholds and code formulas are
visible; nothing is hidden.

## 6. Real-time location privacy
- Browser geolocation requires **explicit user permission** + secure context;
  **IP-based** location is **approximate (city-level)** and only from your
  **public IP**; location is used **only** to fetch weather for that point; it is
  **not stored** (Streamlit session only) and **not sent** anywhere except the
  weather providers you query; **can be cleared**. **Can't verify GPS headless.**
- No API keys are required for wired sources; keyed providers use **your** keys.

## 7. Accessibility & honesty of interface
Readable contrast, scalable text, keyboard-operable Streamlit controls, no
fabricated numbers, clear units + sources. (Not a formal WCAG audit.)

## 8. PWA note
PWA adds installability + a best-effort offline shell; **live weather always
fetches fresh**; offline can't conjure data; **stock Streamlit scopes the service
worker to `/app/static/`**, so full offline of a live app isn't guaranteed.

## 9. Hard limits
It is a **prototype**, not operational meteorology, not a station, not for
life-critical/legal/financial/operational decisions; provider terms + rate limits
apply; weather can't be perfectly predicted. **Verify with authoritative local
meteorological services.**
