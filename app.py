"""OPHION METEO — Streamlit entry point.

Run with:

    streamlit run app.py

All logic lives in the ``weatherx`` package; this file only starts the app.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Make the local package importable regardless of launch directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from weatherx.minimize import render_minimize_control  # noqa: E402
from weatherx.ui import render_app  # noqa: E402

render_minimize_control()
render_app()
