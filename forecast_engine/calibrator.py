"""Self-calibrating MOS model + real-time residual nudging.

Two complementary corrections are applied to the multi-model baseline:

1. **Historical bias correction (MOS)** – a small gradient-boosted
   regression (``HistGradientBoostingRegressor``, with a Ridge fallback)
   trained on archived model-vs-truth pairs for the location.  Features
   include the raw model temperature/humidity/wind/pressure plus
   diurnal (hour) and seasonal (day-of-year) encodings and coordinates.
2. **Real-time residual nudging** – the current observed-minus-model
   residual is blended into the next few hours with an exponential decay
   ``correction(h) = residual * exp(-h / 3.0)``.

All predictions are physically bounded; nothing is extrapolated wildly.
"""

from __future__ import annotations

import math
import pickle
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

MODEL_DIR = Path(__file__).resolve().parent.parent / "data" / "models"

FEATURE_COLUMNS = [
    "temperature_2m_model",
    "relative_humidity_2m_model",
    "dew_point_2m_model",
    "surface_pressure_model",
    "wind_speed_10m_model",
    "hour_sin",
    "hour_cos",
    "doy_sin",
    "doy_cos",
    "latitude",
    "longitude",
]

MIN_TRAINING_ROWS = 48
DECAY_HOURS = 3.0
MAX_NOWCAST_HOURS = 6
MAX_NOWCAST_CORRECTION_C = 8.0


# --------------------------------------------------------------------
# Feature engineering
# --------------------------------------------------------------------
def build_features(
    frame: pd.DataFrame,
    latitude: float | None = None,
    longitude: float | None = None,
) -> pd.DataFrame:
    """Build the model feature matrix from a merged model/truth frame."""
    if frame is None or frame.empty:
        return pd.DataFrame(columns=FEATURE_COLUMNS)

    out = pd.DataFrame(index=frame.index)
    for column in FEATURE_COLUMNS:
        if column in ("hour_sin", "hour_cos", "doy_sin", "doy_cos", "latitude", "longitude"):
            continue
        out[column] = pd.to_numeric(frame.get(column), errors="coerce")

    times = pd.to_datetime(frame.get("time"), errors="coerce")
    hours = times.dt.hour.fillna(0).astype(float)
    doy = times.dt.day_of_year.fillna(1).astype(float)
    out["hour_sin"] = np.sin(2 * math.pi * hours / 24.0)
    out["hour_cos"] = np.cos(2 * math.pi * hours / 24.0)
    out["doy_sin"] = np.sin(2 * math.pi * doy / 365.25)
    out["doy_cos"] = np.cos(2 * math.pi * doy / 365.25)
    out["latitude"] = float(latitude) if latitude is not None else 0.0
    out["longitude"] = float(longitude) if longitude is not None else 0.0

    # Median fill keeps Ridge happy; HGB tolerates NaN natively.
    out = out.replace([np.inf, -np.inf], np.nan)
    return out


def _prepare_xy(
    pairs: pd.DataFrame, latitude: float | None, longitude: float | None
) -> tuple[pd.DataFrame, pd.Series]:
    features = build_features(pairs, latitude, longitude)
    target = pd.to_numeric(pairs.get("temperature_2m_obs"), errors="coerce")
    mask = target.notna()
    features = features[mask].reset_index(drop=True)
    target = target[mask].reset_index(drop=True)
    medians = features.median(numeric_only=True)
    features = features.fillna(medians).fillna(0.0)
    return features, target


# --------------------------------------------------------------------
# Training
# --------------------------------------------------------------------
def _new_estimator(kind: str):
    if kind == "hgb":
        from sklearn.ensemble import HistGradientBoostingRegressor

        return HistGradientBoostingRegressor(
            max_iter=250,
            learning_rate=0.06,
            max_depth=4,
            l2_regularization=0.5,
            min_samples_leaf=12,
            random_state=42,
        )
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    return make_pipeline(StandardScaler(), Ridge(alpha=2.0))


def _error_stats(truth: np.ndarray, predicted: np.ndarray) -> dict:
    errors = predicted - truth
    n = int(len(errors))
    if n == 0:
        return {"n": 0, "mae": None, "rmse": None, "bias": None}
    return {
        "n": n,
        "mae": round(float(np.mean(np.abs(errors))), 3),
        "rmse": round(float(np.sqrt(np.mean(errors**2))), 3),
        "bias": round(float(np.mean(errors)), 3),
    }


def train_calibrator(
    pairs: pd.DataFrame,
    latitude: float | None = None,
    longitude: float | None = None,
    min_rows: int = MIN_TRAINING_ROWS,
) -> dict | None:
    """Train and evaluate the MOS corrector.  Returns ``None`` if too little data."""
    if pairs is None or pairs.empty:
        return None

    features, target = _prepare_xy(pairs, latitude, longitude)
    if len(features) < min_rows:
        return None

    split = max(min_rows // 2, int(len(features) * 0.8))
    split = min(split, len(features) - 8)
    if split <= 0:
        return None

    x_train, x_test = features.iloc[:split], features.iloc[split:]
    y_train, y_test = target.iloc[:split], target.iloc[split:]
    raw_test = x_test["temperature_2m_model"].to_numpy(dtype=float)

    bundle = None
    for kind in ("hgb", "ridge"):
        try:
            estimator = _new_estimator(kind)
            estimator.fit(x_train, y_train)
            predicted = np.asarray(estimator.predict(x_test), dtype=float)
            bundle = {
                "model": estimator,
                "kind": kind,
                "features": FEATURE_COLUMNS,
                "target": "temperature_2m_obs",
                "latitude": latitude,
                "longitude": longitude,
                "n": int(len(features)),
                "n_train": int(len(x_train)),
                "n_test": int(len(x_test)),
                "trained_at": datetime.now(timezone.utc).isoformat(),
            }
            break
        except Exception:  # pragma: no cover - estimator availability
            continue

    if bundle is None:
        return None

    raw_stats = _error_stats(y_test.to_numpy(dtype=float), raw_test)
    corrected_stats = _error_stats(y_test.to_numpy(dtype=float), predicted)
    improvement = None
    if raw_stats["mae"] and corrected_stats["mae"] is not None:
        improvement = round(
            100.0 * (raw_stats["mae"] - corrected_stats["mae"]) / raw_stats["mae"], 1
        )

    bundle["metrics"] = {
        "n": int(len(y_test)),
        "raw_mae": raw_stats["mae"],
        "raw_rmse": raw_stats["rmse"],
        "raw_bias": raw_stats["bias"],
        "corrected_mae": corrected_stats["mae"],
        "corrected_rmse": corrected_stats["rmse"],
        "corrected_bias": corrected_stats["bias"],
        "improvement_pct": improvement,
    }
    return bundle


# --------------------------------------------------------------------
# Persistence
# --------------------------------------------------------------------
def model_path(
    latitude: float,
    longitude: float,
    models_dir: Path | str | None = None,
) -> Path:
    root = Path(models_dir) if models_dir else MODEL_DIR
    return root / f"{latitude:+.2f}_{longitude:+.2f}.pkl"


def save_bundle(bundle: dict, path: Path | str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        pickle.dump(bundle, handle, protocol=4)
    return path


def load_bundle(path: Path | str) -> dict | None:
    path = Path(path)
    if not path.is_file():
        return None
    try:
        with path.open("rb") as handle:
            bundle = pickle.load(handle)
        if isinstance(bundle, dict) and "model" in bundle:
            return bundle
    except (OSError, pickle.UnpicklingError, EOFError, AttributeError, ValueError):
        return None
    return None


def load_or_train(
    latitude: float,
    longitude: float,
    pairs: pd.DataFrame | None = None,
    models_dir: Path | str | None = None,
    train: bool = False,
) -> dict | None:
    """Load a cached location model; optionally train if missing."""
    path = model_path(latitude, longitude, models_dir)
    bundle = load_bundle(path)
    if bundle is not None:
        return bundle
    if not train or pairs is None or pairs.empty:
        return None
    bundle = train_calibrator(pairs, latitude, longitude)
    if bundle is not None:
        save_bundle(bundle, path)
    return bundle


# --------------------------------------------------------------------
# Prediction
# --------------------------------------------------------------------
def predict_temperature(
    bundle: dict,
    frame: pd.DataFrame,
    latitude: float | None = None,
    longitude: float | None = None,
    clip_margin_c: float = 20.0,
) -> np.ndarray:
    """Bounded corrected temperature for each row of ``frame``."""
    features = build_features(frame, latitude, longitude)
    if features.empty:
        return np.array([], dtype=float)
    features = features.reindex(columns=bundle.get("features", FEATURE_COLUMNS))
    medians = features.median(numeric_only=True)
    features = features.fillna(medians).fillna(0.0)

    predicted = np.asarray(bundle["model"].predict(features), dtype=float)
    baseline = pd.to_numeric(frame.get("temperature_2m_model"), errors="coerce").to_numpy(dtype=float)

    predicted = np.where(np.isfinite(predicted), predicted, baseline)
    lower = np.where(np.isfinite(baseline), baseline - clip_margin_c, -70.0)
    upper = np.where(np.isfinite(baseline), baseline + clip_margin_c, 60.0)
    predicted = np.clip(predicted, np.minimum(lower, upper), np.maximum(lower, upper))
    return np.clip(predicted, -70.0, 60.0)


# --------------------------------------------------------------------
# Real-time residual nudging (nowcasting)
# --------------------------------------------------------------------
def residual(observed: float | None, predicted: float | None) -> float | None:
    """Observed minus model-predicted value at t = 0."""
    if observed is None or predicted is None:
        return None
    if not (math.isfinite(observed) and math.isfinite(predicted)):
        return None
    return float(observed) - float(predicted)


def residual_nudge(
    observed: float | None,
    predicted: float | None,
    horizon_hours: float,
    decay_hours: float = DECAY_HOURS,
) -> float:
    """``correction(h) = residual * exp(-h / decay)`` (0 for h < 0)."""
    res = residual(observed, predicted)
    if res is None or horizon_hours < 0:
        return 0.0
    return float(res * math.exp(-float(horizon_hours) / max(0.1, float(decay_hours))))


def apply_nowcast(
    corrected_values: np.ndarray | list[float],
    times: Any,
    observed_now: float | None,
    model_now: float | None,
    now: datetime | None = None,
    decay_hours: float = DECAY_HOURS,
    max_hours: float = MAX_NOWCAST_HOURS,
    max_correction: float = MAX_NOWCAST_CORRECTION_C,
) -> np.ndarray:
    """Blend the live residual into the next ``max_hours`` hours."""
    values = np.asarray(corrected_values, dtype=float).copy()
    if values.size == 0 or residual(observed_now, model_now) is None:
        return values

    timestamps = pd.to_datetime(pd.Series(times), errors="coerce")
    if now is None:
        anchor = timestamps.dropna().iloc[0] if not timestamps.dropna().empty else None
    else:
        anchor = pd.Timestamp(now)
    if anchor is None:
        return values

    for index, stamp in enumerate(timestamps):
        if pd.isna(stamp) or index >= values.size:
            continue
        horizon = (stamp - anchor).total_seconds() / 3600.0
        if horizon < 0 or horizon > max_hours:
            continue
        correction = residual_nudge(observed_now, model_now, horizon, decay_hours)
        correction = max(-max_correction, min(max_correction, correction))
        if np.isfinite(values[index]):
            values[index] += correction
    return values


def climatology_offset(
    ensemble_mean: float | None,
    normal: float | None,
    max_offset: float = 5.0,
) -> float:
    """Seasonal bias from reanalysis normals (bounded, 0 when unknown)."""
    if ensemble_mean is None or normal is None:
        return 0.0
    if not (math.isfinite(ensemble_mean) and math.isfinite(normal)):
        return 0.0
    offset = float(normal) - float(ensemble_mean)
    return max(-max_offset, min(max_offset, offset))
