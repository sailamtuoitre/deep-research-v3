from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue


class PlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    version: Annotated[int, Field(strict=True, gt=0)]
    subquestions: list[str]
    criteria: dict[str, JsonValue]
    queries: list[str]
    sources: list[str]
    created_at: AwareDatetime
