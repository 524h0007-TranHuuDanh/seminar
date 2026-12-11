"""autocomplete-service: gợi ý địa chỉ khi gõ, và Place Detail để chốt phiên gõ."""

from fastapi import Query

from app import places
from common.maps.app import create_map_app
from common.schemas import GeocodeResult, ProviderName, Suggestion

app = create_map_app("autocomplete-service")


@app.get("/api/places/autocomplete", response_model=list[Suggestion])
async def autocomplete(
    q: str = Query(min_length=1, max_length=200),
    session: str | None = Query(default=None, description="Gộp nhiều lần gõ thành 1 phiên tính tiền"),
    lat: float | None = Query(default=None, ge=-90, le=90),
    lng: float | None = Query(default=None, ge=-180, le=180),
):
    near = (lat, lng) if lat is not None and lng is not None else None
    return await places.autocomplete(q, session, near)


@app.get("/api/places/detail", response_model=GeocodeResult)
async def place_detail(
    place_id: str = Query(min_length=1),
    session: str | None = None,
    place_provider: ProviderName | None = Query(default=None, alias="provider"),
):
    return await places.detail(place_id, session, place_provider)
