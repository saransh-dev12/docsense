"""FastAPI application factory and the module-level `app` (used by uvicorn and Vercel)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from docsense import __version__
from docsense.api.routes import ask, documents, invoices, review, system, traces
from docsense.config import get_settings
from docsense.ingest.parsing import UploadRejected
from docsense.llm.types import DailyCapExceeded, LLMInvalidOutput, LLMUnavailable
from docsense.services.review import ReviewError
from docsense.services.runtime import ProviderNotConfigured

logger = logging.getLogger("docsense")
_REQUEST_BODY_SLACK = 64 * 1024


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="docsense",
        version=__version__,
        docs_url=None,  # the Swagger UI loads scripts from a CDN, which the CSP forbids
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.middleware("http")(_security_headers_and_size_guard)
    _register_error_handlers(app)
    for router in (
        system.router,
        documents.router,
        invoices.router,
        review.router,
        ask.router,
        traces.router,
    ):
        app.include_router(router)
    return app


async def _security_headers_and_size_guard(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    settings = get_settings()
    declared = request.headers.get("content-length")
    if (
        declared is not None
        and declared.isdigit()
        and (int(declared) > settings.max_upload_bytes + _REQUEST_BODY_SLACK)
    ):
        return JSONResponse(
            status_code=413,
            content={"detail": "the request body is larger than the upload limit"},
        )
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
    )
    return response


def _register_error_handlers(app: FastAPI) -> None:
    def problem(status_code: int, message: str) -> JSONResponse:
        return JSONResponse(status_code=status_code, content={"detail": message})

    @app.exception_handler(UploadRejected)
    async def _upload_rejected(_: Request, exc: UploadRejected) -> JSONResponse:
        return problem(exc.status_code, exc.message)

    @app.exception_handler(ReviewError)
    async def _review_error(_: Request, exc: ReviewError) -> JSONResponse:
        return problem(exc.status_code, exc.message)

    @app.exception_handler(DailyCapExceeded)
    async def _cap(_: Request, exc: DailyCapExceeded) -> JSONResponse:
        return problem(429, "the daily model-call budget is used up; try again tomorrow")

    @app.exception_handler(LLMUnavailable)
    async def _unavailable(_: Request, exc: LLMUnavailable) -> JSONResponse:
        logger.warning("model provider unavailable: %s", exc)
        return problem(503, "the language model is unavailable right now; try again later")

    @app.exception_handler(LLMInvalidOutput)
    async def _invalid(_: Request, exc: LLMInvalidOutput) -> JSONResponse:
        logger.warning("model output rejected: %s", exc)
        return problem(502, "the language model returned an answer that failed validation")

    @app.exception_handler(ProviderNotConfigured)
    async def _not_configured(_: Request, exc: ProviderNotConfigured) -> JSONResponse:
        return problem(503, str(exc))


app = create_app()
