"""Street and waterway geometry from OpenStreetMap, served from the files on disk."""

import gzip

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.services import osm

router = APIRouter(prefix="/data-collection", tags=["Streets"])


def _geojson_response(request: Request, gz_body: bytes) -> Response:
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(
            gz_body,
            media_type="application/geo+json",
            headers={
                "Content-Encoding": "gzip",
                "Vary": "Accept-Encoding",
                "Cache-Control": "public, max-age=86400",
            },
        )
    return Response(
        gzip.decompress(gz_body),
        media_type="application/geo+json",
        headers={"Cache-Control": "public, max-age=86400"},
    )


# Pre-compressed GeoJSON stays under serverless payload limits and avoids parsing 80,000 roads.
@router.get("/streets", summary="Chennai road network as GeoJSON")
async def get_streets(request: Request) -> Response:
    return _geojson_response(request, await osm.streets_gz_bytes())


@router.get("/waterways", summary="Chennai rivers, canals and drains as GeoJSON")
async def get_waterways(request: Request) -> Response:
    return _geojson_response(request, await osm.waterways_gz_bytes())
