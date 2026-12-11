from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID


INITIAL_PLAN_VERSION = 1


@dataclass(frozen=True)
class Plan:
    id: UUID
    run_id: UUID
    version: int
    subquestions: list[str]
    criteria: dict[str, Any]
    queries: list[str]
    sources: list[str]
    created_at: datetime
