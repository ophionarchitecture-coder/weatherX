"""Floating minimize control for the whole app.

Mounts a small in-page button (Streamlit components v2, no iframe) that hides
all of Streamlit's UI and leaves a single floating pill to restore it. This is
useful on hosted deployments where there is no native "minimize app" control.
The minimized state is remembered in localStorage across reloads.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

_JS = """
export default function (component) {
  // Global chrome: a button appended outside #root so it survives hiding the app.
  const STYLE_ID = "ophion-minimize-style";
  const BUTTON_ID = "ophion-float-toggle";
  const STORAGE_KEY = "ophionMinimized";

  let style = document.getElementById(STYLE_ID);
  if (!style) {
    style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = `
      body.ophion-minimized #root,
      body.ophion-minimized #stFloatingOverlayPortal,
      body.ophion-minimized .stToastContainer { display: none !important; }
      #ophion-float-toggle {
        position: fixed; right: 18px; bottom: 18px; z-index: 2147483647;
        border: 1px solid var(--st-primary-color, #0e7fc4);
        border-radius: 999px; padding: 9px 14px; cursor: pointer;
        background: var(--st-primary-color, #0e7fc4); color: #fff;
        font: 600 13px/1.2 inherit; box-shadow: 0 6px 20px rgba(0,0,0,.25);
      }
      #ophion-float-toggle:hover { filter: brightness(1.1); }
      body.ophion-minimized #ophion-float-toggle { padding: 12px 18px; font-size: 14px; }
    `;
    document.head.appendChild(style);
  }

  let button = document.getElementById(BUTTON_ID);
  if (!button) {
    button = document.createElement("button");
    button.id = BUTTON_ID;
    button.type = "button";
    document.body.appendChild(button);
    button.addEventListener("click", function () {
      const minimized = document.body.classList.toggle("ophion-minimized");
      try { localStorage.setItem(STORAGE_KEY, minimized ? "1" : "0"); } catch (e) {}
      updateLabel();
    });
  }

  function updateLabel() {
    const minimized = document.body.classList.contains("ophion-minimized");
    button.textContent = minimized ? "🌦️ OPHION METEO" : "— Minimize";
    button.title = minimized ? "Expand OPHION METEO" : "Minimize OPHION METEO";
    button.setAttribute("aria-label", button.title);
  }

  let remembered = false;
  try { remembered = localStorage.getItem(STORAGE_KEY) === "1"; } catch (e) {}
  if (remembered) document.body.classList.add("ophion-minimized");
  updateLabel();

  // Called only when Streamlit unmounts the component.
  return function () {
    if (button && button.parentNode) button.parentNode.removeChild(button);
    if (style && style.parentNode) style.parentNode.removeChild(style);
  };
}
"""

_minimize_component: Any = None
try:  # components v2 requires Streamlit >= 1.67
    from streamlit.components.v2 import component as _v2_component

    _minimize_component = _v2_component("weatherx_minimize", js=_JS)
except Exception:  # pragma: no cover - older Streamlit installs
    _minimize_component = None


def render_minimize_control() -> None:
    """Mount the floating minimize/restore button once per app run."""
    if _minimize_component is not None:
        _minimize_component(key="ophion_minimize_toggle")
