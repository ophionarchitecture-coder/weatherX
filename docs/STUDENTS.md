# OPHION METEO for students

This app is built to **help learn**, not just display numbers. It's honest about
what's measured vs. modelled, shows **formulas + units + sources**, and pairs a
clean real-weather interface with a full meteorology reference.

## What students get
- **📚 Meteorology Reference tab:** WMO weather-code table, **unit conversions**,
  key concepts, suggested exercises.
- **🔬 Meteorologist Workspace:** raw + **derived thermodynamics** (e_s, e_a, VPD,
  dew-point deficit, RH recomputed, mixing ratio, specific humidity, virtual
  temperature, air density, Kelvin), wind conventions + **Beaufort**, pressure
  (surface vs MSL/QNH), provenance, **SYNOP + METAR + WMO codes**, and **generate
  METAR/SYNOP for a location** (+ ask-if-no-station).
- **Model vs observation honesty:** Open-Meteo/NASA = estimates; **OGIMET/NWS =
  real station observations**; clearly labelled. See `docs/TRUST.md`.
- **Locations:** presets + **all African airports** (+ custom + real-time GPS).
- **Real data:** Open-Meteo, **NASA POWER agroclimatology**, real **METAR**,
  real **SYNOP**, cross-check accuracy.

## No API keys needed for the wired sources. 

## Suggested classroom use
1. Compare **model forecast** vs **real station METAR/SYNOP** for a station.
2. Recompute **RH from T & T_d**, **VPD**, **mixing ratio**, **T_v**, **ρ**; check vs app.
3. Decode real **METAR/SYNOP**; identify each **group**; find what's missing (partial).
4. Encode a synoptic observation; compare to a real **OGIMET** report; discuss QC.
5. Track a **diurnal cycle**; explain pressure tendency, dew-point spread, clouds.
6. Use **NASA POWER** vs **Open-Meteo** to discuss source differences + accuracy.
7. Look up any **African airport**; compare modelled vs measured (if METAR available).
