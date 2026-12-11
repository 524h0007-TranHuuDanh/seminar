"""Khung cho service có gọi nhà cung cấp bản đồ: đóng kết nối HTTP khi tắt."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from common.maps.providers import provider
from common.web import create_app


@asynccontextmanager
async def _lifespan(app: FastAPI):
    yield
    await provider.aclose()


def create_map_app(title: str) -> FastAPI:
    return create_app(title, lifespan=_lifespan)
