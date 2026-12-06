"""MetPy-based meteorological calculations (with graceful degradation).

Thin, unit-explicit wrappers over ``metpy.calc`` for the derived meteorological
quantities used by the Meteorologist and Everyday views:

* dew point            (temperature + relative humidity)
* wet-bulb temperature (pressure + temperature + dew point)
* mixing ratio         (vapour pressure + total pressure)
* heat index           (temperature + relative humidity)
* apparent temperature (feels-like, temperature + RH + wind)
* wind chill           (temperature + wind speed)

Public helpers return plain ``float | None`` values (no pint quantities leak out).
MetPy is the preferred engine; pure-math implementations in
:mod:`weatherx.meteorology` (or closed-form approximations below) are used when
MetPy is missing, raises, or returns an unusable result.  Nothing here performs
network access.

Explicit units: temperature [deg C], pressure [hPa], relative humidity [%],
wind [km/h], mixing ratio [g kg-1].
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .meteorology import (
    air_density_kg_m3,
    mixing_ratio_g_per_kg,
    specific_humidity_g_per_kg,
    vapor_pressure_deficit_hpa,
    vapor_pressure_from_rh_hpa,
    virtual_temperature_c,
)

try:  # MetPy is an optional heavy dependency; degrade gracefully when absent.
    from metpy.calc import (
        apparent_temperature as _calc_apparent_temperature,
    )
    from metpy.calc import (
        dewpoint_from_relative_humidity as _calc_dewpoint_from_rh,
    )
    from metpy.calc import heat_index as _calc_heat_index
    from metpy.calc import mixing_ratio as _calc_mixing_ratio
    from metpy.calc import wet_bulb_temperature as _calc_wet_bulb
    from metpy.calc import windchill as _calc_windchill
    from metpy.units import units as _units

    _HAVE_MPY = True
except Exception:  # pragma: no cover - exercised via monkeypatched import failures
    _HAVE_MPY = False
    _units = None


# --------------------------------------------------------------------
# Small numeric helpers (plain floats, explicit units)
# --------------------------------------------------------------------
def _f(value: Any) -> float | None:
    """Finite float coercion, or None."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _inv_magnus(e_hpa: float) -> float:
    """Inverse Magnus: vapour pressure [hPa] -> dew point [deg C]."""
    if e_hpa is None or e_hpa <= 0:
        return float("nan")
    ln = math.log(e_hpa / 6.112)
    return (243.12 * ln) / (17.62 - ln)


def _es_from_c(temp_c: float) -> float:
    """Saturation vapour pressure [hPa] via Magnus."""
    return 6.112 * math.exp((17.62 * temp_c) / (243.12 + temp_c))


def _rh_from_dew_point(temp_c: float, dew_c: float) -> float | None:
    """Relative humidity [%] from temperature + dew point via Magnus."""
    if temp_c is None or dew_c is None or dew_c > temp_c + 0.01:
        return None
    e = _es_from_c(dew_c)
    es = _es_from_c(temp_c)
    if es <= 0:
        return None
    return max(1.0, min(100.0, 100.0 * e / es))


def _mp_float(value: Any) -> float | None:
    """Convert a MetPy/pint result (scalar or size-1 array) to a plain float."""
    try:
        if value is None:
            return None
        magnitude = getattr(value, "magnitude", value)
        # MetPy masks out-of-domain results (e.g. heat index below 80 deg F).
        # Masked arrays keep garbage in their data buffer, so check before casting.
        if np.ma.is_masked(magnitude):
            return None
        if hasattr(magnitude, "size") and magnitude.size != 1:
            return None
        if hasattr(magnitude, "item") and getattr(magnitude, "size", 1) == 1:
            magnitude = magnitude.item()
        if np.ma.is_masked(magnitude):
            return None
        result = float(np.asarray(magnitude).item()) if hasattr(magnitude, "shape") else float(magnitude)
        return result if math.isfinite(result) else None
    except Exception:
        return None


def _plausible(value: float | None, low: float, high: float) -> bool:
    return value is not None and math.isfinite(value) and low < value < high


# --------------------------------------------------------------------
# Thin MetPy wrappers (return None on any failure)
# --------------------------------------------------------------------
def _mp_dewpoint(temp_c: float, rh: float) -> float | None:
    if not _HAVE_MPY:
        return None
    try:
        return _mp_float(
            _calc_dewpoint_from_rh(temp_c * _units("degC"), rh * _units("percent"))
        )
    except Exception:
        return None


def _mp_wet_bulb(pressure_hpa: float, temp_c: float, dew_point_c: float) -> float | None:
    if not _HAVE_MPY:
        return None
    try:
        return _mp_float(
            _calc_wet_bulb(
                pressure_hpa * _units("hPa"),
                temp_c * _units("degC"),
                dew_point_c * _units("degC"),
            )
        )
    except Exception:
        return None


def _mp_mixing_ratio(pressure_hpa: float, vapor_pressure_hpa: float) -> float | None:
    if not _HAVE_MPY:
        return None
    try:
        candidate = _mp_float(
            _calc_mixing_ratio(
                vapor_pressure_hpa * _units("hPa"), pressure_hpa * _units("hPa")
            )
        )
        # MetPy returns kg/kg; expose g/kg.
        return None if candidate is None else candidate * 1000.0
    except Exception:
        return None


def _mp_heat_index(temp_c: float, rh: float) -> float | None:
    if not _HAVE_MPY:
        return None
    try:
        return _mp_float(_calc_heat_index(temp_c * _units("degC"), rh * _units("percent")))
    except Exception:
        return None


def _mp_apparent_temperature(temp_c: float, rh: float, wind_kmh: float) -> float | None:
    if not _HAVE_MPY:
        return None
    try:
        return _mp_float(
            _calc_apparent_temperature(
                temp_c * _units("degC"),
                rh * _units("percent"),
                (wind_kmh / 3.6) * _units("m/s"),
            )
        )
    except Exception:
        return None


def _mp_wind_chill(temp_c: float, wind_kmh: float) -> float | None:
    if not _HAVE_MPY:
        return None
    try:
        return _mp_float(
            _calc_windchill(temp_c * _units("degC"), (wind_kmh / 3.6) * _units("m/s"))
        )
    except Exception:
        return None


# --------------------------------------------------------------------
# Closed-form fallbacks (used only when MetPy is unavailable/implausible)
# --------------------------------------------------------------------
def _fallback_heat_index(temp_c: float, rh: float) -> float:
    """Rothfusz regression (NWS), evaluated in deg F and converted back."""
    if temp_c < 26.7:  # 80 deg F: the regression is not defined/meaningful below this
        return float(temp_c)
    t = temp_c * 9.0 / 5.0 + 32.0
    hi = (
        -42.379
        + 2.04901523 * t
        + 10.14333127 * rh
        - 0.22475541 * t * rh
        - 0.00683783 * t * t
        - 0.05481717 * rh * rh
        + 0.00122874 * t * t * rh
        + 0.00085282 * t * rh * rh
        - 0.00000199 * t * t * rh * rh
    )
    return float((hi - 32.0) * 5.0 / 9.0)


def _fallback_wet_bulb(temp_c: float, dew_c: float) -> float:
    """Stull (2011) approximation, using RH reconstructed from the dew point."""
    rh = _rh_from_dew_point(temp_c, dew_c)
    if rh is None:
        return float(temp_c - max(0.0, temp_c - dew_c) * 0.5)
    rh = max(5.0, min(99.0, rh))
    return float(
        temp_c * math.atan(0.151977 * math.sqrt(rh + 8.313659))
        + math.atan(temp_c + rh)
        - math.atan(rh - 1.676331)
        + 0.00391838 * rh ** 1.5 * math.atan(0.023101 * rh)
        - 4.686035
    )


def _fallback_wind_chill(temp_c: float, wind_kmh: float) -> float:
    """NWS wind-chill formula (deg F / mph), converted to metric."""
    t_f = temp_c * 9.0 / 5.0 + 32.0
    v_mph = wind_kmh * 0.621371
    if t_f > 50.0 or v_mph <= 3.0:
        return float(temp_c)
    wc_f = 35.74 + 0.6215 * t_f - 35.75 * (v_mph ** 0.16) + 0.4275 * t_f * (v_mph ** 0.16)
    return float((wc_f - 32.0) * 5.0 / 9.0)


def _fallback_apparent_temperature(temp_c: float, rh: float, wind_kmh: float) -> float:
    """Steadman apparent temperature (Australian BoM form), valid across the range.

    AT = T + 0.33 e - 0.70 v - 4.00, with e in hPa and v in m/s.
    """
    e = vapor_pressure_from_rh_hpa(temp_c, rh)
    v_ms = (wind_kmh or 0.0) / 3.6
    return float(temp_c + 0.33 * e - 0.70 * v_ms - 4.00)


# --------------------------------------------------------------------
# Dew point
# --------------------------------------------------------------------
def dew_point(
    temp_c: float | None,
    relative_humidity: float | None,
    pressure_hpa: float | None = None,
) -> float | None:
    """Dew point [deg C] from temperature + relative humidity (0-100 [%])."""
    temp_c = _f(temp_c)
    rh = _f(relative_humidity)
    if temp_c is None or rh is None:
        return None
    rh = max(0.0, min(100.0, rh))
    metpy_value = _mp_dewpoint(temp_c, rh)
    if _plausible(metpy_value, -80.0, 60.0) and metpy_value <= temp_c + 0.5:
        return float(metpy_value)
    return float(_inv_magnus(_es_from_c(temp_c) * (rh / 100.0)))


# --------------------------------------------------------------------
# Wet-bulb temperature
# --------------------------------------------------------------------
def wet_bulb(
    pressure_hpa: float | None,
    temp_c: float | None,
    dew_point_c: float | None,
) -> float | None:
    """Wet-bulb temperature [deg C] from pressure + temperature + dew point."""
    pressure_hpa = _f(pressure_hpa)
    temp_c = _f(temp_c)
    dew_c = _f(dew_point_c)
    if pressure_hpa is None or temp_c is None or dew_c is None:
        return None
    metpy_value = _mp_wet_bulb(pressure_hpa, temp_c, dew_c)
    if _plausible(metpy_value, -80.0, 60.0) and dew_c - 0.5 <= metpy_value <= temp_c + 0.5:
        return float(metpy_value)
    return _fallback_wet_bulb(temp_c, dew_c)


# --------------------------------------------------------------------
# Mixing ratio
# --------------------------------------------------------------------
def mixing_ratio(
    pressure_hpa: float | None, vapor_pressure_hpa: float | None
) -> float | None:
    """Mixing ratio w [g kg-1] = 622 e / (p - e)."""
    pressure_hpa = _f(pressure_hpa)
    e = _f(vapor_pressure_hpa)
    if pressure_hpa is None or e is None or pressure_hpa <= e or pressure_hpa <= 0:
        return None
    metpy_value = _mp_mixing_ratio(pressure_hpa, e)
    if _plausible(metpy_value, 0.0, 100.0):
        return float(metpy_value)
    value = mixing_ratio_g_per_kg(e, pressure_hpa)
    return float(value) if value is not None else None


# --------------------------------------------------------------------
# Heat index
# --------------------------------------------------------------------
def heat_index(temp_c: float | None, relative_humidity: float | None) -> float | None:
    """NOAA heat index [deg C] from temperature + relative humidity.

    Below 26.7 °C (80 °F) the heat index is conventionally defined as the air
    temperature, so the regression is not applied there.
    """
    temp_c = _f(temp_c)
    rh = _f(relative_humidity)
    if temp_c is None or rh is None:
        return None
    rh = max(0.0, min(100.0, rh))
    if temp_c < 26.7:
        return float(temp_c)
    metpy_value = _mp_heat_index(temp_c, rh)
    if (
        _plausible(metpy_value, -60.0, 80.0)
        and metpy_value >= temp_c - 1.0
        and metpy_value <= temp_c + 20.0
    ):
        return float(metpy_value)
    return _fallback_heat_index(temp_c, rh)


# --------------------------------------------------------------------
# Apparent temperature (feels-like) with wind
# --------------------------------------------------------------------
def apparent_temperature(
    temp_c: float | None, relative_humidity: float | None, wind_kmh: float | None
) -> float | None:
    """Apparent temperature [deg C] (feels-like) from T + RH + wind."""
    temp_c = _f(temp_c)
    rh = _f(relative_humidity)
    wind_kmh = _f(wind_kmh)
    if temp_c is None or rh is None:
        return None
    rh = max(0.0, min(100.0, rh))
    if wind_kmh is not None and wind_kmh > 0:
        metpy_value = _mp_apparent_temperature(temp_c, rh, wind_kmh)
        if _plausible(metpy_value, -60.0, 80.0) and metpy_value >= temp_c - 25.0:
            return float(metpy_value)
    return _fallback_apparent_temperature(temp_c, rh, wind_kmh or 0.0)


# --------------------------------------------------------------------
# Wind chill
# --------------------------------------------------------------------
def wind_chill(temp_c: float | None, wind_kmh: float | None) -> float | None:
    """Wind chill [deg C] from temperature + wind speed [km/h].

    Returns the ambient temperature when it is too warm or too calm for a
    meaningful wind-chill value.
    """
    temp_c = _f(temp_c)
    wind_kmh = _f(wind_kmh)
    if temp_c is None:
        return None
    if wind_kmh is None or wind_kmh < 4.8:
        return float(temp_c)
    metpy_value = _mp_wind_chill(temp_c, wind_kmh)
    if _plausible(metpy_value, -80.0, 60.0) and metpy_value <= temp_c + 0.5:
        return float(metpy_value)
    return _fallback_wind_chill(temp_c, wind_kmh)


# --------------------------------------------------------------------
# Comfort / derived bundle for display
# --------------------------------------------------------------------
def comfort_indices(
    temp_c: float | None,
    relative_humidity: float | None,
    wind_kmh: float | None,
    pressure_hpa: float | None = None,
) -> dict[str, Any]:
    """Bundle comfort-related derived quantities for UI display.

    Missing inputs never raise: unavailable entries are simply ``None``.
    """
    temp_c = _f(temp_c)
    rh = _f(relative_humidity)
    wind_kmh = _f(wind_kmh)
    pressure_hpa = _f(pressure_hpa)
    if rh is not None:
        rh = max(0.0, min(100.0, rh))

    dew = dew_point(temp_c, rh, pressure_hpa)
    vapor_pressure = (
        vapor_pressure_from_rh_hpa(temp_c, rh)
        if temp_c is not None and rh is not None
        else None
    )
    w = mixing_ratio(pressure_hpa, vapor_pressure) if vapor_pressure is not None else None

    return {
        "temperature_c": temp_c,
        "relative_humidity": rh,
        "dew_point_c": dew,
        "wet_bulb_c": wet_bulb(pressure_hpa, temp_c, dew),
        "vapor_pressure_hpa": vapor_pressure,
        "vapor_pressure_deficit_hpa": (
            vapor_pressure_deficit_hpa(temp_c, rh)
            if temp_c is not None and rh is not None
            else None
        ),
        "mixing_ratio_g_per_kg": w,
        "specific_humidity_g_per_kg": (
            specific_humidity_g_per_kg(vapor_pressure, pressure_hpa)
            if vapor_pressure is not None and pressure_hpa is not None
            else None
        ),
        "heat_index_c": heat_index(temp_c, rh),
        "apparent_temperature_c": apparent_temperature(temp_c, rh, wind_kmh),
        "wind_chill_c": wind_chill(temp_c, wind_kmh),
        "virtual_temperature_c": (
            virtual_temperature_c(temp_c, w)
            if temp_c is not None and w is not None
            else None
        ),
        "air_density_kg_m3": (
            air_density_kg_m3(pressure_hpa, temp_c, w or 0.0)
            if pressure_hpa is not None and temp_c is not None
            else None
        ),
    }
