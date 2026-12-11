"""Chennai's roads and waterways from OpenStreetMap, as GeoJSON files on disk.

Neither changes day to day, so each is fetched from Overpass once and kept in app/data;
the street index, the router and the terrain conditioning all read those files.
"""

import gzip
import json
from pathlib import Path
from typing import Any

import httpx

from app import config
from app.errors import Unavailable, UpstreamError

OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
OVERPASS_URL = OVERPASS_URLS[0]

# Road classes worth routing and flood-mapping; footpaths and tracks are left out, they
# would triple the payload without adding streets a vehicle or drain overflow uses.
ROAD_TYPES = "|".join([
    "motorway", "trunk", "primary", "secondary", "tertiary",
    "unclassified", "residential", "motorway_link", "trunk_link",
    "primary_link", "secondary_link", "tertiary_link",
])

_SOUTH, _WEST, _NORTH, _EAST = config.CHENNAI_BBOX
STREETS_QUERY = f"""
[out:json][timeout:60];
way["highway"~"^({ROAD_TYPES})$"]({_SOUTH},{_WEST},{_NORTH},{_EAST});
(._;>;);
out body;
"""
# Rivers, canals and nullahs, a little past the box so a channel leaving it still drains.
# The terrain burns them into the DEM, where 30 m cells otherwise read every road
# embankment across a canal as a dam.
WATERWAYS_QUERY = f"""
[out:json][timeout:120];
way["waterway"~"^(river|canal|stream|drain)$"]({_SOUTH - 0.02},{_WEST - 0.02},{_NORTH + 0.02},{_EAST + 0.02});
(._;>;);
out body;
"""


async def _overpass(query: str) -> dict[str, Any]:
    # Overpass rejects requests with no identifying User-Agent (HTTP 406).
    timeout = 45.0 if config.IS_SERVERLESS else 150.0
    last_status: int | None = None
    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": config.USER_AGENT}) as client:
        for url in OVERPASS_URLS:
            try:
                response = await client.post(url, data={"data": query})
            except httpx.RequestError as exc:
                last_exc = exc
                continue
            if response.status_code == 200:
                return response.json()
            last_status = response.status_code
    if last_status is not None:
        raise UpstreamError(f"Overpass API returned HTTP {last_status}.")
    raise Unavailable("Could not reach the OpenStreetMap Overpass API.") from last_exc


def _lines(data: dict[str, Any], properties) -> dict[str, Any]:
    """Overpass node/way JSON as a FeatureCollection of lines."""
    nodes = {e["id"]: (e["lon"], e["lat"]) for e in data["elements"] if e["type"] == "node"}
    features = []
    for element in data["elements"]:
        if element["type"] != "way":
            continue
        coords = [nodes[n] for n in element["nodes"] if n in nodes]
        # A way clipped by the box edge can be left with one node; a line needs two, or
        # GeoJSON consumers draw it as a stray point marker.
        if len(coords) < 2:
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {"id": element["id"], **properties(element.get("tags", {}))},
        })
    return {"type": "FeatureCollection", "features": features}


def _road(tags: dict[str, str]) -> dict[str, Any]:
    return {
        "name": tags.get("name"),
        "highway": tags.get("highway"),
        # A bridge deck sits metres above the DEM cell under it, which is the river;
        # the flood model skips bridges rather than drown them.
        "bridge": tags.get("bridge", "no") != "no",
        "tunnel": tags.get("tunnel", "no") != "no",
    }


def _waterway(tags: dict[str, str]) -> dict[str, Any]:
    return {"name": tags.get("name"), "waterway": tags.get("waterway"), "tunnel": tags.get("tunnel")}


def _existing(primary: Path, gz_path: Path) -> Path | None:
    if primary.exists():
        return primary
    if gz_path.exists():
        return gz_path
    tmp = config.CACHE_DIR / primary.name
    if tmp.exists():
        return tmp
    tmp_gz = config.CACHE_DIR / gz_path.name
    if tmp_gz.exists():
        return tmp_gz
    return None


def existing_streets_path() -> Path | None:
    return _existing(config.STREETS_GEOJSON, config.STREETS_GEOJSON_GZ)


def existing_waterways_path() -> Path | None:
    return _existing(config.WATERWAYS_GEOJSON, config.WATERWAYS_GEOJSON_GZ)


def read_geojson(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))


def load_streets() -> dict[str, Any]:
    path = existing_streets_path()
    return read_geojson(path) if path is not None else {"type": "FeatureCollection", "features": []}


def load_waterways() -> dict[str, Any]:
    path = existing_waterways_path()
    return read_geojson(path) if path is not None else {"type": "FeatureCollection", "features": []}


async def _cached(path: Path, gz_path: Path, query: str, properties) -> Path:
    found = _existing(path, gz_path)
    if found is not None:
        return found
    geojson = _lines(await _overpass(query), properties)
    payload = json.dumps(geojson, separators=(",", ":")).encode("utf-8")
    target = config.CACHE_DIR / path.name if config.IS_SERVERLESS else path
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        return target
    except OSError:
        fallback = config.CACHE_DIR / path.name
        fallback.parent.mkdir(parents=True, exist_ok=True)
        fallback.write_bytes(payload)
        return fallback


async def _gz_bytes(path: Path, gz_path: Path, query: str, properties) -> bytes:
    found = await _cached(path, gz_path, query, properties)
    raw = found.read_bytes()
    return raw if found.suffix == ".gz" else gzip.compress(raw, 5)


async def streets_file() -> Path:
    """The road network GeoJSON, fetched on first use."""
    return await _cached(config.STREETS_GEOJSON, config.STREETS_GEOJSON_GZ, STREETS_QUERY, _road)


async def waterways_file() -> Path:
    """The rivers, canals and drains GeoJSON, fetched on first use."""
    return await _cached(config.WATERWAYS_GEOJSON, config.WATERWAYS_GEOJSON_GZ, WATERWAYS_QUERY, _waterway)


async def streets_gz_bytes() -> bytes:
    return await _gz_bytes(config.STREETS_GEOJSON, config.STREETS_GEOJSON_GZ, STREETS_QUERY, _road)


async def waterways_gz_bytes() -> bytes:
    return await _gz_bytes(config.WATERWAYS_GEOJSON, config.WATERWAYS_GEOJSON_GZ, WATERWAYS_QUERY, _waterway)
