"""Lightweight local history store for OPHION forecast verification.

Uses the Python standard-library ``sqlite3`` (no extra dependency).  The
database lives at ``data/ophion_history.db`` by default and records:

* **forecast_runs** – every hybrid forecast hour we produced, with the raw
  model value and the OPHION-corrected value side by side.
* **observations** – real station observations (nearest METAR).
* **verification** – MAE / RMSE / bias summaries, both from training pairs
  and from live forecast-vs-observation joins.

Nothing here invents data: a score is only reported when real pairs exist.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

DEFAULT_DB_PATH = Path(
    os.environ.get(
        "OPHION_DB_PATH",
        Path(__file__).resolve().parent.parent / "data" / "ophion_history.db",
    )
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(db_path: Path | str | None = None) -> None:
    """Create the tables if they do not exist (idempotent)."""
    with _connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS forecast_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                location_key TEXT NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                valid_time TEXT NOT NULL,
                variable TEXT NOT NULL,
                raw_value REAL,
                corrected_value REAL,
                source TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_runs_loc_var_time
                ON forecast_runs (location_key, variable, valid_time);

            CREATE TABLE IF NOT EXISTS observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observed_at TEXT NOT NULL,
                location_key TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                station TEXT,
                temperature_c REAL,
                dew_point_c REAL,
                pressure_hpa REAL,
                wind_speed_kmh REAL,
                wind_direction_deg REAL,
                raw TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_obs_loc_time
                ON observations (location_key, observed_at);

            CREATE TABLE IF NOT EXISTS verification (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                computed_at TEXT NOT NULL,
                location_key TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                variable TEXT NOT NULL,
                source TEXT,
                n INTEGER,
                raw_mae REAL,
                raw_rmse REAL,
                raw_bias REAL,
                corrected_mae REAL,
                corrected_rmse REAL,
                corrected_bias REAL
            );
            CREATE INDEX IF NOT EXISTS idx_ver_loc_var
                ON verification (location_key, variable);
            """
        )


def location_key(latitude: float, longitude: float) -> str:
    """Stable key so nearby requests share verification history."""
    return f"{float(latitude):+.2f},{float(longitude):+.2f}"


def record_forecast_runs(
    latitude: float,
    longitude: float,
    times: Iterable[Any],
    raw_values: Iterable[Any],
    corrected_values: Iterable[Any],
    variable: str = "temperature_2m",
    source: str = "ophion_hybrid",
    db_path: Path | str | None = None,
    min_interval_minutes: float = 10.0,
) -> int:
    """Insert one row per forecast hour. Returns the number of rows written.

    Repeated Streamlit reruns are de-duplicated: a fresh batch is skipped
    when the same location/variable was recorded within
    ``min_interval_minutes``.
    """
    init_db(db_path)
    key = location_key(latitude, longitude)
    created = _utc_now()

    if min_interval_minutes > 0:
        with _connect(db_path) as conn:
            row = conn.execute(
                """
                SELECT created_at FROM forecast_runs
                WHERE location_key = ? AND variable = ?
                ORDER BY id DESC LIMIT 1
                """,
                (key, variable),
            ).fetchone()
        if row and row["created_at"]:
            try:
                last = datetime.fromisoformat(str(row["created_at"]))
                age_minutes = (datetime.now(timezone.utc) - last).total_seconds() / 60.0
                if age_minutes < min_interval_minutes:
                    return 0
            except (TypeError, ValueError):
                pass
    rows = []
    for when, raw, corrected in zip(times, raw_values, corrected_values):
        if when is None:
            continue
        rows.append(
            (
                created,
                key,
                float(latitude),
                float(longitude),
                str(when),
                variable,
                _maybe_float(raw),
                _maybe_float(corrected),
                source,
            )
        )
    if not rows:
        return 0
    with _connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO forecast_runs
                (created_at, location_key, latitude, longitude, valid_time,
                 variable, raw_value, corrected_value, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    return len(rows)


def record_observation(
    latitude: float,
    longitude: float,
    observed_at: str,
    station: str | None = None,
    temperature_c: float | None = None,
    dew_point_c: float | None = None,
    pressure_hpa: float | None = None,
    wind_speed_kmh: float | None = None,
    wind_direction_deg: float | None = None,
    raw: str | None = None,
    db_path: Path | str | None = None,
) -> None:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO observations
                (observed_at, location_key, latitude, longitude, station,
                 temperature_c, dew_point_c, pressure_hpa, wind_speed_kmh,
                 wind_direction_deg, raw)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                observed_at,
                location_key(latitude, longitude),
                float(latitude),
                float(longitude),
                station,
                _maybe_float(temperature_c),
                _maybe_float(dew_point_c),
                _maybe_float(pressure_hpa),
                _maybe_float(wind_speed_kmh),
                _maybe_float(wind_direction_deg),
                raw,
            ),
        )


def record_verification(
    latitude: float,
    longitude: float,
    metrics: dict,
    variable: str = "temperature_2m",
    source: str = "training_pairs",
    db_path: Path | str | None = None,
) -> None:
    """Store a MAE/RMSE summary produced by the calibrator."""
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO verification
                (computed_at, location_key, latitude, longitude, variable,
                 source, n, raw_mae, raw_rmse, raw_bias,
                 corrected_mae, corrected_rmse, corrected_bias)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _utc_now(),
                location_key(latitude, longitude),
                float(latitude),
                float(longitude),
                variable,
                source,
                int(metrics.get("n") or 0),
                _maybe_float(metrics.get("raw_mae")),
                _maybe_float(metrics.get("raw_rmse")),
                _maybe_float(metrics.get("raw_bias")),
                _maybe_float(metrics.get("corrected_mae")),
                _maybe_float(metrics.get("corrected_rmse")),
                _maybe_float(metrics.get("corrected_bias")),
            ),
        )


def latest_verification(
    latitude: float,
    longitude: float,
    variable: str = "temperature_2m",
    db_path: Path | str | None = None,
) -> dict | None:
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM verification
            WHERE location_key = ? AND variable = ?
            ORDER BY id DESC LIMIT 1
            """,
            (location_key(latitude, longitude), variable),
        ).fetchone()
    return dict(row) if row else None


def _hour_key(value: Any) -> str | None:
    """Normalise a timestamp to 'YYYY-MM-DDTHH' for joining."""
    if value is None:
        return None
    text = str(value).replace(" ", "T")
    return text[:13]


def live_scoreboard(
    latitude: float,
    longitude: float,
    variable: str = "temperature_2m",
    db_path: Path | str | None = None,
) -> dict:
    """Join stored forecasts with stored observations and score them.

    Returns ``{"status": "insufficient"|"ok", "n": int, "raw": {...},
    "corrected": {...}}``.  It never fabricates a score when pairs are
    missing.
    """
    init_db(db_path)
    key = location_key(latitude, longitude)
    with _connect(db_path) as conn:
        runs = conn.execute(
            """
            SELECT valid_time, raw_value, corrected_value
            FROM forecast_runs
            WHERE location_key = ? AND variable = ?
            """,
            (key, variable),
        ).fetchall()
        observations = conn.execute(
            """
            SELECT observed_at, temperature_c, dew_point_c, pressure_hpa
            FROM observations
            WHERE location_key = ?
            """,
            (key,),
        ).fetchall()

    obs_by_hour: dict[str, float] = {}
    for row in observations:
        value = _target_value(row, variable)
        hour = _hour_key(row["observed_at"])
        if hour and value is not None:
            obs_by_hour[hour] = value

    pairs: list[tuple[float, float, float]] = []
    for row in runs:
        hour = _hour_key(row["valid_time"])
        if hour in obs_by_hour:
            target = obs_by_hour[hour]
            raw = _maybe_float(row["raw_value"])
            corrected = _maybe_float(row["corrected_value"])
            if raw is not None and corrected is not None:
                pairs.append((target, raw, corrected))

    if not pairs:
        return {"status": "insufficient", "n": 0, "raw": None, "corrected": None}

    raw_errors = [raw - target for target, raw, corrected in pairs]
    corr_errors = [corrected - target for target, raw, corrected in pairs]
    return {
        "status": "ok",
        "n": len(pairs),
        "raw": _error_stats(raw_errors),
        "corrected": _error_stats(corr_errors),
    }


def _target_value(row: sqlite3.Row, variable: str) -> float | None:
    if variable.startswith("temperature"):
        return _maybe_float(row["temperature_c"])
    if variable.startswith("dew"):
        return _maybe_float(row["dew_point_c"])
    if "pressure" in variable:
        return _maybe_float(row["pressure_hpa"])
    return None


def _error_stats(errors: list[float]) -> dict:
    n = len(errors)
    if not n:
        return {"mae": None, "rmse": None, "bias": None}
    mae = sum(abs(e) for e in errors) / n
    rmse = (sum(e * e for e in errors) / n) ** 0.5
    bias = sum(errors) / n
    return {"mae": round(mae, 3), "rmse": round(rmse, 3), "bias": round(bias, 3)}


def _maybe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number
