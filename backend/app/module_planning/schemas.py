from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue

from .domain import PlanCriterion, PlanQuery, PlanSubquestion


class PlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    version: Annotated[int, Field(strict=True, gt=0)]
    subquestions: list[PlanSubquestion] | list[str]
    criteria: list[PlanCriterion] | dict[str, JsonValue]
    queries: list[PlanQuery] | list[str]
    sources: list[str]
    created_at: AwareDatetime
