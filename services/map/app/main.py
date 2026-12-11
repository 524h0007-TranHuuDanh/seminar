"""map-service: bản đồ nền và đường đi (Directions) để vẽ."""

from fastapi import Request

from app import basemap, directions
from app.schemas import RouteRequest, RouteResponse
from common.errors import ProblemError
from common.maps.app import create_map_app
from common.maps.providers import provider

app = create_map_app("map-service")


@app.get("/api/map/config")
async def map_config(request: Request):
    """Style bản đồ nền cho MapLibre, của nhà cung cấp đang dùng."""
    problem = provider.basemap_problem()
    if problem:
        raise problem
    info = {"provider": provider.name, "attribution": provider.attribution}
    try:
        return {**info, "style": await basemap.style(str(request.base_url))}
    except ProblemError:
        fallback = provider.basemap_fallback()
        if fallback is None:
            raise
        return {**info, **fallback}


@app.post("/api/route", response_model=RouteResponse)
async def route(request: RouteRequest):
    return await directions.route(request)
