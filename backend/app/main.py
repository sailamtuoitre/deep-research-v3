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
from app.shared.adapter.groq import GroqLLM


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Khởi tạo logging và LLM dùng chung trong vòng đời backend."""
    setup_logging()
    settings = get_settings()
    if settings.groq_api_key is None or not settings.groq_api_key.get_secret_value():
        if settings.screening_agent == "llm":
            raise RuntimeError("SCREENING_AGENT=llm requires a Groq API key.")
        app.state.llm = None
        app.state.screening_agent = FixedScreeningAgent()
        yield
        return

    async with httpx.AsyncClient() as client:
        app.state.llm = GroqLLM(
            client, api_key=settings.groq_api_key.get_secret_value(), model=settings.groq_model
        )
        app.state.screening_agent = (
            ScreeningAgent(app.state.llm) if settings.screening_agent == "llm" else FixedScreeningAgent()
        )
        yield


class ResearchAPI(FastAPI):
    """Keep request IDs available while rendering unhandled errors."""

    def build_middleware_stack(self) -> ASGIApp:
        return RequestIDMiddleware(super().build_middleware_stack())


app = ResearchAPI(lifespan=lifespan)
app.include_router(v1_router)
