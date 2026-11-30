"""Progressive Web App support for the Streamlit app.

Streamlit serves ``static/`` at ``/app/static`` when
``server.enableStaticServing=true``.  We inject a ``<link rel="manifest">``,
icons, theme colors, and register a service worker (``static/sw.js``).

**Honest limits:** stock Streamlit serves the service worker from
``/app/static/sw.js``; root-scope (``/``) service-worker control usually
requires serving ``/sw.js`` at the site root (or a ``Service-Worker-Allowed``
header) and a secure context (HTTPS / localhost).  This adds PWA-style
installability + a best-effort offline shell; full offline of a live
Streamlit app isn't guaranteed.  Weather data is always fetched fresh.
"""

from __future__ import annotations

import streamlit as st

MANIFEST_URL = "/app/static/manifest.json"
SW_URL = "/app/static/sw.js"
FAVICON_URL = "/app/static/favicon.svg"
THEME_COLOR = "#0e7fc4"
BACKGROUND_COLOR = "#eef3f9"

PWA_HTML = f"""
<link rel="manifest" href="{MANIFEST_URL}">
<link rel="icon" type="image/svg+xml" href="{FAVICON_URL}">
<link rel="apple-touch-icon" href="/app/static/icons/icon-192.svg">
<meta name="theme-color" content="{THEME_COLOR}">
<meta name="application-name" content="OPHION METEO">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="Meteo">
<meta name="mobile-web-app-capable" content="yes">
<meta name="description" content="Honest real-weather app: model data, clearly labelled. For everyone & meteorology students.">
"""


def inject_pwa() -> None:
    """Inject manifest/icons/meta + register the service worker."""
    # st.markdown(unsafe_allow_html) reliably injects <link>/<meta>.
    st.markdown(PWA_HTML, unsafe_allow_html=True)
    # st.html is NOT iframed and can run JS (needed for SW registration).
    st.html(
        f"""
        <script>
        (function () {{
          if (!('serviceWorker' in navigator)) {{ return; }}
          var scope = '{SW_URL}'.replace(/[^/]+$/, '');
          navigator.serviceWorker.register('{SW_URL}', {{ scope: scope }})
            .then(function (reg) {{
              console.info('[OPHION METEO] service worker registered', reg.scope);
            }})
            .catch(function (err) {{
              console.warn('[OPHION METEO] service worker registration failed (offline shell unavailable):', err);
            }});
        }})();
        </script>
        """,
        unsafe_allow_javascript=True,
    )
