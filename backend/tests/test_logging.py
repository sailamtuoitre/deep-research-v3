import asyncio
import io
import logging
import subprocess
import sys
from uuid import UUID

import httpx
from fastapi import FastAPI

from app.core.logging import ContextFilter, log_context
from app.core.request_id import RequestIDMiddleware


def test_setup_logging_is_idempotent() -> None:
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import logging; from app.core.logging import setup_logging; "
            "setup_logging(); handlers = tuple(logging.getLogger().handlers); "
            "setup_logging(); assert len(handlers) == 1; "
            "assert tuple(logging.getLogger().handlers) == handlers",
        ],
        check=True,
    )


def test_uvicorn_uses_shared_text_format() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import logging; from app.core.logging import setup_logging, log_context; "
            "setup_logging(); assert logging.getLogger('sqlalchemy.engine').level == logging.WARNING; "
            "assert logging.getLogger('httpx').level == logging.WARNING; "
            "with_context = log_context(request_id='request-1', run_id='run-1'); "
            "with_context.__enter__(); logging.getLogger('uvicorn.access').warning('request served')",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert len(result.stdout.splitlines()) == 1
    assert "WARNING" in result.stdout
    assert "uvicorn.access [request_id=request-1 run_id=run-1] request served" in result.stdout


def test_concurrent_requests_keep_their_own_log_context() -> None:
    async def exercise() -> None:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(request_id)s %(run_id)s %(message)s"))
        handler.addFilter(ContextFilter())
        logger = logging.Logger("test.context")
        logger.addHandler(handler)
        both_arrived = asyncio.Event()
        arrivals = 0

        api = FastAPI()

        @api.get("/{run_id}")
        async def endpoint(run_id: str) -> dict[str, str]:
            nonlocal arrivals
            with log_context(run_id=run_id):
                arrivals += 1
                if arrivals == 2:
                    both_arrived.set()
                await both_arrived.wait()
                logger.info("node completed")
            logger.info("request completed")
            return {"run_id": run_id}

        transport = httpx.ASGITransport(app=RequestIDMiddleware(api))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            first, second = await asyncio.wait_for(
                asyncio.gather(
                    client.get("/one", headers={"X-Request-ID": "caller-id"}),
                    client.get("/two"),
                ),
                timeout=5,
            )

        assert first.status_code == second.status_code == 200
        assert first.headers["X-Request-ID"] == "caller-id"
        generated_id = second.headers["X-Request-ID"]
        assert UUID(generated_id).version == 4

        logger.info("outside request")
        records = stream.getvalue().splitlines()
        assert len(records) == 5
        assert set(records) == {
            "caller-id one node completed",
            f"{generated_id} two node completed",
            "caller-id - request completed",
            f"{generated_id} - request completed",
            "- - outside request",
        }

    asyncio.run(exercise())
