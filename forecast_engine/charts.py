"""Interactive Plotly charts for the OPHION dual-layer UI.

Plotly is optional at import time: if it is missing, the ``*_figure``
helpers return ``None`` and the UI falls back to Streamlit's native
charts.  This keeps the app usable on minimal installs.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

try:  # pragma: no cover - exercised implicitly by the UI
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    PLOTLY_AVAILABLE = True
except Exception:  # pragma: no cover
    go = None
    make_subplots = None
    PLOTLY_AVAILABLE = False

ACCENT = "#0e7fc4"
ACCENT_2 = "#14a3d6"
GOOD = "#0f9d6c"
WARN = "#d97706"
DANGER = "#dc2626"
MUTED = "#5a6b80"
BAND = "rgba(20, 163, 214, 0.18)"
TEXT = "#243449"
GRID = "rgba(30, 60, 95, 0.08)"

BASE_LAYOUT = {
    "height": 380,
    "margin": {"l": 8, "r": 8, "t": 34, "b": 8},
    "paper_bgcolor": "rgba(0,0,0,0)",
    "plot_bgcolor": "rgba(0,0,0,0)",
    "font": {"family": "Inter, system-ui, sans-serif", "color": TEXT, "size": 12},
    "hovermode": "x unified",
    "legend": {
        "orientation": "h",
        "yanchor": "bottom",
        "y": 1.02,
        "xanchor": "left",
        "x": 0,
        "font": {"size": 11},
    },
}


def _xaxis(title: str = "") -> dict:
    return {
        "title": title,
        "tickformat": "%a %d\n%H:%M",
        "nticks": 9,
        "tickangle": 0,
        "automargin": True,
        "showgrid": False,
        "linecolor": GRID,
    }


def _yaxis(title: str) -> dict:
    return {
        "title": title,
        "gridcolor": GRID,
        "zeroline": False,
        "automargin": True,
    }


def rainfall_outlook_figure(
    hourly: pd.DataFrame,
    ensemble: dict | None = None,
    rain_threshold: float = 0.1,
    height: int = 400,
):
    """Hourly rain bars + cumulative line + ensemble uncertainty band."""
    if not PLOTLY_AVAILABLE or hourly is None or hourly.empty:
        return None

    frame = hourly.copy().reset_index(drop=True)
    times = pd.to_datetime(frame.get("time"), errors="coerce")
    rain = pd.to_numeric(frame.get("precipitation"), errors="coerce").fillna(0).clip(lower=0)
    cumulative = rain.cumsum()

    figure = make_subplots(specs=[[{"secondary_y": True}]])
    figure.add_trace(
        go.Bar(
            x=times,
            y=rain,
            name="Hourly rain (mm)",
            marker_color=ACCENT,
            opacity=0.75,
            hovertemplate="%{y:.1f} mm<extra></extra>",
        ),
        secondary_y=False,
    )

    low = high = None
    if ensemble:
        low_frame = ensemble.get("low")
        high_frame = ensemble.get("high")
        if (
            low_frame is not None and high_frame is not None
            and "precipitation" in low_frame.columns and "precipitation" in high_frame.columns
        ):
            low = pd.to_numeric(
                low_frame["precipitation"].reindex(pd.DatetimeIndex(times)).ffill(), errors="coerce"
            )
            high = pd.to_numeric(
                high_frame["precipitation"].reindex(pd.DatetimeIndex(times)).ffill(), errors="coerce"
            )

    if low is not None and high is not None:
        figure.add_trace(
            go.Scatter(
                x=times, y=high, mode="lines", line={"width": 0},
                showlegend=False, hoverinfo="skip",
            ),
            secondary_y=False,
        )
        figure.add_trace(
            go.Scatter(
                x=times, y=low, mode="lines", line={"width": 0},
                fill="tonexty", fillcolor=BAND,
                name="Ensemble min–max",
                hoverinfo="skip",
            ),
            secondary_y=False,
        )

    figure.add_trace(
        go.Scatter(
            x=times, y=cumulative, mode="lines",
            name="Cumulative (mm)",
            line={"color": GOOD, "width": 2.6},
            hovertemplate="%{y:.1f} mm<extra></extra>",
        ),
        secondary_y=True,
    )

    figure.add_hline(
        y=rain_threshold, line_dash="dot", line_color=MUTED, line_width=1,
        annotation_text=f"rain-hour threshold {rain_threshold:.2f} mm",
        annotation_position="top left",
        annotation_font={"size": 10, "color": MUTED},
    )

    figure.update_layout(**{**BASE_LAYOUT, "height": height, "bargap": 0.05})
    figure.update_xaxes(**_xaxis())
    figure.update_yaxes(**_yaxis("Hourly rain (mm)"), secondary_y=False)
    figure.update_yaxes(**_yaxis("Cumulative (mm)"), secondary_y=True)
    return figure


def ensemble_temperature_figure(
    mean_frame: pd.DataFrame,
    low_frame: pd.DataFrame | None = None,
    high_frame: pd.DataFrame | None = None,
    models: dict[str, pd.DataFrame] | None = None,
    hybrid: pd.DataFrame | None = None,
    height: int = 420,
    highlight: str | None = None,
):
    """Multi-model temperature spread with the OPHION hybrid overlay."""
    if not PLOTLY_AVAILABLE or mean_frame is None or mean_frame.empty:
        return None

    figure = go.Figure()
    times = mean_frame.index

    if low_frame is not None and high_frame is not None and "temperature_2m" in mean_frame:
        low = pd.to_numeric(low_frame.get("temperature_2m"), errors="coerce")
        high = pd.to_numeric(high_frame.get("temperature_2m"), errors="coerce")
        if low is not None and high is not None:
            figure.add_trace(go.Scatter(
                x=times, y=high, mode="lines", line={"width": 0},
                showlegend=False, hoverinfo="skip",
            ))
            figure.add_trace(go.Scatter(
                x=times, y=low, mode="lines", line={"width": 0},
                fill="tonexty", fillcolor=BAND,
                name="Model spread", hoverinfo="skip",
            ))

    if models:
        palette = [ACCENT_2, WARN, GOOD, MUTED]
        for index, (key, frame) in enumerate(models.items()):
            if frame is None or frame.empty or "temperature_2m" not in frame:
                continue
            series = frame.set_index("time")["temperature_2m"]
            is_highlight = highlight == key
            figure.add_trace(go.Scatter(
                x=series.index, y=series.values, mode="lines",
                name=key.replace("_", " ").upper(),
                line={
                    "color": palette[index % len(palette)],
                    "width": 3.0 if is_highlight else 1.2,
                    "dash": "solid" if is_highlight else "dot",
                },
                opacity=1.0 if (is_highlight or not highlight) else 0.55,
                hovertemplate="%{y:.1f} °C<extra>" + key + "</extra>",
            ))

    if "temperature_2m" in mean_frame:
        figure.add_trace(go.Scatter(
            x=times, y=pd.to_numeric(mean_frame["temperature_2m"], errors="coerce"),
            mode="lines", name="Ensemble mean",
            line={"color": MUTED, "width": 2},
        ))

    if hybrid is not None and not hybrid.empty and "temperature_2m" in hybrid:
        figure.add_trace(go.Scatter(
            x=pd.to_datetime(hybrid["time"]), y=pd.to_numeric(hybrid["temperature_2m"], errors="coerce"),
            mode="lines", name="OPHION corrected",
            line={"color": ACCENT, "width": 3.2},
        ))

    figure.update_layout(**{**BASE_LAYOUT, "height": height})
    figure.update_xaxes(**_xaxis())
    figure.update_yaxes(**_yaxis("Temperature (°C)"))
    return figure


def ensemble_precipitation_figure(
    mean_frame: pd.DataFrame,
    low_frame: pd.DataFrame | None = None,
    high_frame: pd.DataFrame | None = None,
    hybrid: pd.DataFrame | None = None,
    height: int = 380,
):
    """Ensemble precipitation range with the hybrid series."""
    if not PLOTLY_AVAILABLE or mean_frame is None or mean_frame.empty:
        return None
    if "precipitation" not in mean_frame:
        return None

    figure = go.Figure()
    times = mean_frame.index

    if low_frame is not None and high_frame is not None:
        low = pd.to_numeric(low_frame.get("precipitation"), errors="coerce")
        high = pd.to_numeric(high_frame.get("precipitation"), errors="coerce")
        if low is not None and high is not None:
            figure.add_trace(go.Scatter(
                x=times, y=high, mode="lines", line={"width": 0},
                showlegend=False, hoverinfo="skip",
            ))
            figure.add_trace(go.Scatter(
                x=times, y=low, mode="lines", line={"width": 0},
                fill="tonexty", fillcolor=BAND,
                name="Model range", hoverinfo="skip",
            ))

    figure.add_trace(go.Bar(
        x=times, y=pd.to_numeric(mean_frame["precipitation"], errors="coerce"),
        name="Ensemble mean", marker_color=ACCENT, opacity=0.7,
    ))
    if hybrid is not None and not hybrid.empty and "precipitation" in hybrid:
        figure.add_trace(go.Scatter(
            x=pd.to_datetime(hybrid["time"]), y=pd.to_numeric(hybrid["precipitation"], errors="coerce"),
            mode="lines", name="OPHION corrected",
            line={"color": GOOD, "width": 2.4},
        ))

    figure.update_layout(**{**BASE_LAYOUT, "height": height, "bargap": 0.05})
    figure.update_xaxes(**_xaxis())
    figure.update_yaxes(**_yaxis("Precipitation (mm/h)"))
    return figure
