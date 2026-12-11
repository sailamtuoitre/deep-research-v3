from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from .domain import RunStatus


class CreateRunRequest(BaseModel):
    """Dữ liệu client gửi khi tạo một lượt nghiên cứu."""

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class RunResponse(BaseModel):
    """Các trường công khai khi tạo hoặc đọc một lượt nghiên cứu."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    question: str
    status: RunStatus
    stage: str | None
    state_version: Annotated[int, Field(strict=True, gt=0)]
    created_at: AwareDatetime
    updated_at: AwareDatetime
