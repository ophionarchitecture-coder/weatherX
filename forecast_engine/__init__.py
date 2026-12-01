"""OPHION forecast engine: multi-model hybrid, calibration and narration.

Public surface used by the Streamlit UI:

* :func:`build_hybrid_forecast` – the OPHION corrected forecast.
* :func:`train_location_model` – train / cache a local MOS model.
* :mod:`narrator` – plain-English translators.
* :mod:`charts` – interactive Plotly figures.
* :mod:`storage` – SQLite verification history.
"""

from __future__ import annotations

from . import calibrator, charts, data_fetcher, narrator, pipeline, storage
from .pipeline import build_hybrid_forecast, train_location_model

__all__ = [
    "build_hybrid_forecast",
    "train_location_model",
    "calibrator",
    "charts",
    "data_fetcher",
    "narrator",
    "pipeline",
    "storage",
]
