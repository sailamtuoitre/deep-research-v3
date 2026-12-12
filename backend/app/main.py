from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.types import ASGIApp

from app.api.v1.router import router as v1_router
from app.core.logging import setup_logging
from app.core.request_id import RequestIDMiddleware


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Configure process logging at startup."""
    setup_logging()
    yield


class ResearchAPI(FastAPI):
    """Keep request IDs available while rendering unhandled errors."""

    def build_middleware_stack(self) -> ASGIApp:
        return RequestIDMiddleware(super().build_middleware_stack())


app = ResearchAPI(lifespan=lifespan)
app.include_router(v1_router)
