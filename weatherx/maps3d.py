"""Real interactive 3D map from public, keyless sources.

Rendered inside a Streamlit iframe (``st.iframe``) so the MapLibre
JavaScript reliably executes.  Sources:

* **Vector style:** OpenFreeMap *Liberty* (OpenStreetMap data, no key).
* **3D terrain:** AWS "Terrarium" elevation tiles (public DEM).
* **3D buildings:** OSM ``building`` layer from the vector style.
* **Engine:** MapLibre GL JS (open source).

Honest limits: needs internet + WebGL; public tile services can change
or rate-limit; the map shows **terrain and the selected location**, not
measured weather.  Nothing here is a weather observation.
"""

from __future__ import annotations

import html
import json

import streamlit as st

MAPLIBRE_VERSION = "3.6.2"
MAPLIBRE_JS = f"https://unpkg.com/maplibre-gl@{MAPLIBRE_VERSION}/dist/maplibre-gl.js"
MAPLIBRE_CSS = f"https://unpkg.com/maplibre-gl@{MAPLIBRE_VERSION}/dist/maplibre-gl.css"
OPENFREEMAP_STYLE = "https://tiles.openfreemap.org/styles/liberty"
TERRARIUM_DEM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"


def _map_document(
    latitude: float,
    longitude: float,
    *,
    label: str,
    zoom: float,
    pitch: float,
    bearing: float,
    terrain_exaggeration: float,
    show_terrain: bool,
    show_3d_buildings: bool,
    height: int,
) -> str:
    safe_label = html.escape(label or "")
    center = [float(longitude), float(latitude)]
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<link rel="stylesheet" href="{MAPLIBRE_CSS}" />
<style>
  html, body {{ margin: 0; padding: 0; height: 100%; background: #eef3f9; }}
  #map {{ position: absolute; inset: 0; }}
  .ophion-note {{
    position: absolute; left: 10px; bottom: 26px; z-index: 5;
    font: 12px/1.35 'Inter', system-ui, sans-serif; color: #243449;
    background: rgba(255,255,255,.88); border: 1px solid rgba(30,60,95,.14);
    border-radius: 8px; padding: 6px 9px; max-width: 300px;
  }}
  .ophion-error {{
    position: absolute; inset: 0; z-index: 10; display: none;
    align-items: center; justify-content: center; padding: 24px;
    font: 14px/1.5 'Inter', system-ui, sans-serif; color: #5a6b80;
    background: #eef3f9; text-align: center;
  }}
</style>
</head>
<body>
<div id="map"></div>
<div class="ophion-note">Terrain + location only — <b>not</b> measured weather.</div>
<div id="ophion-error" class="ophion-error">
  3D map unavailable. Check internet access and WebGL support in this browser.
</div>
<script src="{MAPLIBRE_JS}"></script>
<script>
(function () {{
  var center = {json.dumps(center)};
  var label = {json.dumps(safe_label)};
  var errorBox = document.getElementById('ophion-error');

  function fail(message) {{
    if (message) {{ console.warn('[OPHION 3D]', message); }}
    errorBox.style.display = 'flex';
  }}

  if (typeof maplibregl === 'undefined') {{
    fail('MapLibre did not load from the CDN.');
    return;
  }}

  var map;
  try {{
    map = new maplibregl.Map({{
      container: 'map',
      style: '{OPENFREEMAP_STYLE}',
      center: center,
      zoom: {json.dumps(float(zoom))},
      pitch: {json.dumps(float(pitch))},
      bearing: {json.dumps(float(bearing))},
      antialias: true,
      attributionControl: true
    }});
  }} catch (error) {{
    fail(error && error.message ? error.message : 'Map construction failed.');
    return;
  }}

  window.ophionMap = map;
  map.addControl(new maplibregl.NavigationControl({{ visualizePitch: true }}), 'top-right');
  map.addControl(new maplibregl.ScaleControl(), 'bottom-left');

  var marker = new maplibregl.Marker({{ color: '#0e7fc4' }}).setLngLat(center).addTo(map);
  if (label) {{
    marker.setPopup(new maplibregl.Popup({{ offset: 24 }}).setHTML('<b>' + label + '</b>'));
  }}

  map.on('error', function (event) {{
    if (event && event.error) {{ console.warn('[OPHION 3D] map error:', event.error.message || event.error); }}
  }});

  map.on('load', function () {{
    try {{
      if ({json.dumps(bool(show_terrain))}) {{
        map.addSource('terrain', {{
          type: 'raster-dem',
          tiles: ['{TERRARIUM_DEM}'],
          encoding: 'terrarium',
          tileSize: 256,
          maxzoom: 15
        }});
        map.setTerrain({{ source: 'terrain', exaggeration: {json.dumps(float(terrain_exaggeration))} }});
        if (map.setSky) {{
          map.setSky({{ 'sky-color': '#bfd9f2', 'horizon-color': '#e8f1f9', 'fog-color': '#e8f1f9' }});
        }}
      }}
    }} catch (error) {{
      console.warn('[OPHION 3D] terrain failed', error);
    }}

    try {{
      if ({json.dumps(bool(show_3d_buildings))}) {{
        var style = map.getStyle();
        var vectorSource = null;
        Object.keys(style.sources || {{}}).forEach(function (key) {{
          if (style.sources[key].type === 'vector' && !vectorSource) {{ vectorSource = key; }}
        }});
        if (vectorSource) {{
          var already3d = (style.layers || []).some(function (layer) {{
            return layer.type === 'fill-extrusion';
          }});
          if (!already3d) {{
            map.addLayer({{
              id: 'ophion-3d-buildings',
              source: vectorSource,
              'source-layer': 'building',
              type: 'fill-extrusion',
              minzoom: 13,
              paint: {{
                'fill-extrusion-color': '#a8b9cc',
                'fill-extrusion-height': ['coalesce', ['get', 'render_height'], ['get', 'height'], 0],
                'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], ['get', 'min_height'], 0],
                'fill-extrusion-opacity': 0.82
              }}
            }});
          }}
        }}
      }}
    }} catch (error) {{
      console.warn('[OPHION 3D] buildings failed', error);
    }}
  }});

  setTimeout(function () {{
    if (!map.loaded()) {{ fail('The map did not finish loading in time.'); }}
  }}, 20000);
}})();
</script>
</body>
</html>"""


def render_3d_map(
    latitude: float,
    longitude: float,
    *,
    label: str = "",
    height: int = 520,
    zoom: float = 12.0,
    pitch: float = 60.0,
    bearing: float = -20.0,
    terrain_exaggeration: float = 1.4,
    show_3d_buildings: bool = True,
    show_terrain: bool = True,
) -> None:
    """Render the public-source 3D map."""
    document = _map_document(
        latitude, longitude,
        label=label, zoom=zoom, pitch=pitch, bearing=bearing,
        terrain_exaggeration=terrain_exaggeration,
        show_terrain=show_terrain,
        show_3d_buildings=show_3d_buildings,
        height=height,
    )
    if hasattr(st, "iframe"):
        st.iframe(document, height=height)
    else:  # Streamlit < 1.67 fallback
        import streamlit.components.v1 as components
        components.html(document, height=height, scrolling=False)
