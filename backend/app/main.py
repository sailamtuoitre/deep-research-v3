from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from starlette.types import ASGIApp

from app.api.v1.router import router as v1_router
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.request_id import RequestIDMiddleware
from app.module_screening.agent import FixedScreeningAgent, ScreeningAgent
from app.shared.adapter.groq import create_groq_llm


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Khởi tạo logging và LLM dùng chung trong vòng đời backend."""
    setup_logging()
    settings = get_settings()
    stage_keys = settings.groq_stage_keys()
    if settings.screening_agent == "llm" and "screening" not in stage_keys:
        raise RuntimeError("SCREENING_AGENT=llm requires GROQ_API_KEY2 or GROQ_API_KEY.")

    async with httpx.AsyncClient() as client:
        llm = create_groq_llm(client, settings=settings)
        app.state.llm = llm if "planning" in stage_keys else None
        app.state.reading_llm = llm if "reading" in stage_keys else None
        app.state.screening_agent = (
            ScreeningAgent(llm) if settings.screening_agent == "llm" else FixedScreeningAgent()
        )
        yield


class ResearchAPI(FastAPI):
    """Keep request IDs available while rendering unhandled errors."""

    def build_middleware_stack(self) -> ASGIApp:
        return RequestIDMiddleware(super().build_middleware_stack())


app = ResearchAPI(lifespan=lifespan)
app.include_router(v1_router)
