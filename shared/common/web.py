"""Khung FastAPI chung: lỗi theo RFC 9457 và endpoint /health cho healthcheck."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from common.errors import ProblemError


def create_app(title: str, **kwargs) -> FastAPI:
    app = FastAPI(title=title, **kwargs)

    @app.exception_handler(ProblemError)
    async def problem_handler(request: Request, exc: ProblemError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            media_type="application/problem+json",
            content={
                "type": exc.type,
                "title": exc.title,
                "status": exc.status,
                "detail": exc.detail,
                "instance": str(request.url.path),
            },
        )

    @app.get("/health", tags=["Health"])
    async def health():
        return {"status": "ok"}

    return app
