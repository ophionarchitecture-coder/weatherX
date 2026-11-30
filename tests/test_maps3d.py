"""3D map document builder (no network, no browser)."""

from weatherx.maps3d import _map_document


def test_map_document_uses_public_keyless_sources():
    document = _map_document(
        7.25, 5.2,
        label="Akure", zoom=12, pitch=60, bearing=-20,
        terrain_exaggeration=1.4,
        show_terrain=True, show_3d_buildings=True, height=520,
    )
    assert "maplibre-gl@" in document
    assert "tiles.openfreemap.org" in document
    assert "elevation-tiles-prod/terrarium" in document
    assert "fill-extrusion" in document
    assert "[5.2, 7.25]" in document          # [lon, lat] order
    assert "Akure" in document


def test_map_document_escapes_label():
    document = _map_document(
        0.0, 0.0, label="<script>alert(1)</script>", zoom=10, pitch=0, bearing=0,
        terrain_exaggeration=1.0, show_terrain=False, show_3d_buildings=False, height=300,
    )
    assert "<script>alert(1)</script>" not in document
    assert "&lt;script&gt;" in document
