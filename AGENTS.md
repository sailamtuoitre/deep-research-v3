# Repository Guidelines

## Project Structure & Module Organization

Deep Research V3 is a Python 3.11+ FastAPI backend backed by PostgreSQL. The entry point is `backend/app/main.py`, and `backend/app/api/v1/router.py` assembles the API routes. Research stages live in `backend/app/module_*/`, with workflow orchestration in `backend/app/workflow/` and provider adapters under `backend/app/shared/adapter/`. Put database revisions in `backend/app/alembic/versions/`. See [the codebase map](docs/codebase.md) and [schema reference](docs/schemas.md) for architecture and data contracts.

## Build, Test, and Development Commands

- From the repository root, run `docker compose up -d postgres` to start PostgreSQL 17 on `127.0.0.1:5433` by default.
- In `backend/.env`, set `DATABASE_URL` to `postgresql+psycopg://deep_research:<password>@127.0.0.1:5433/deep_research`, using the credentials and port configured for Compose. See `backend/.env.example` for Screening settings. Keep local credentials and `GROQ_API_KEY` out of Git.
- From `backend/`, run `uv sync --locked` to install dependencies from `uv.lock`, `uv run alembic upgrade head` to apply migrations, and `uv run uvicorn app.main:app --reload` to serve the API locally.

## Coding Style & Naming Conventions

Use four-space indentation, `snake_case` for functions and variables, and `PascalCase` for classes. Preserve existing package casing in paths and imports, including `module_Approval` and `module_Reading`. Follow module boundaries. Keep HTTP handling in `router.py`, request and response models in `schemas.py`, business logic in `service.py` or `domain.py`, and database access in `repository.py` and `models.py`.

## Testing Guidelines

Use pytest with `test_*.py` files and `test_*` functions or methods. Place focused tests in `backend/tests/` and PostgreSQL-backed API tests in `backend/tests/integration/`. From `backend/`, run `uv run python -m pytest tests --ignore=tests/integration` for focused tests or `uv run python -m pytest` for the full suite against a migrated test database. For workflow changes, cover stage handoffs, approval gates, and resume behavior when affected.

## Commit & Pull Request Guidelines

Use short, imperative commit subjects. Include the milestone prefix when applicable, as in `B6: Verify persisted workflow through Screening`. In pull requests, describe the behavior change, list verification commands and outcomes, flag migration or configuration changes, and link the issue or milestone when available.
