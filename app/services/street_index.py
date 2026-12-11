"""Chennai's streets as points every 20 m: the places the flood model reports depth at.

Streets are OpenStreetMap ways (app/data/chennai_streets.geojson). Their vertices can
be hundreds of metres apart on a straight road, so they are densified first. Bridges
are left out: the DEM under a deck is the river below it.
"""

import math
from pathlib import Path
from typing import Any

from app import config
from app.services import diskcache, osm, terrain

# Vertices are laid at least this close along every street, so a depth is resolved
# to within this distance.
SPACING_M = 20.0
_index: dict[str, Any] | None = None


def _metres(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Ground distance; equirectangular is within a millimetre over a few hundred metres."""
    x = (lon2 - lon1) * terrain.M_PER_DEG * math.cos(math.radians((lat1 + lat2) / 2))
    y = (lat2 - lat1) * terrain.M_PER_DEG
    return math.hypot(x, y)


def densify(coords: list[list[float]], spacing_m: float = SPACING_M) -> list[list[float]]:
    """A polyline with extra vertices so no two are further apart than the spacing."""
    out = [list(coords[0])]
    m_per_deg = terrain.M_PER_DEG
    deg2rad = math.pi / 180.0
    cos, hypot, ceil = math.cos, math.hypot, math.ceil
    lon1, lat1 = coords[0]
    for lon2, lat2 in coords[1:]:
        dx = (lon2 - lon1) * m_per_deg * cos((lat1 + lat2) * 0.5 * deg2rad)
        dy = (lat2 - lat1) * m_per_deg
        dist = hypot(dx, dy)
        if dist > spacing_m:
            pieces = ceil(dist / spacing_m)
            dlon, dlat = (lon2 - lon1) / pieces, (lat2 - lat1) / pieces
            for k in range(1, pieces):
                out.append([lon1 + dlon * k, lat1 + dlat * k])
        out.append([lon2, lat2])
        lon1, lat1 = lon2, lat2
    return out


def _build() -> dict[str, Any]:
    streets: list[dict[str, Any]] = []
    if osm.existing_streets_path() is not None:
        collection = osm.load_streets()
        for feature in collection["features"]:
            # A bridge deck is metres above the DEM, which reads the river or canal under
            # it: every flood model would put the channel's water on the deck.
            if feature["properties"].get("bridge"):
                continue
            coords = densify(feature["geometry"]["coordinates"])
            streets.append({"coords": coords, "name": feature["properties"].get("name"),
                            "highway": feature["properties"].get("highway"),
                            "tunnel": bool(feature["properties"].get("tunnel"))})
    return {"streets": streets}


def load() -> dict[str, Any]:
    """Every street, densified."""
    global _index
    if _index is not None:
        return _index

    streets_path = osm.existing_streets_path()
    if streets_path is None:
        _index = {"streets": []}
        return _index
    inputs = [streets_path, Path(__file__), *diskcache.sources(terrain)]
    _index = diskcache.cached("streets", inputs, _build)
    return _index
