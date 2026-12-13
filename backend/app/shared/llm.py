"""Hợp đồng gọi LLM dùng chung cho các agent trong backend."""

from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Lỗi gọi LLM đã được adapter chuyển về hợp đồng dùng chung."""

    code = "llm_error"


class LLMTimeoutError(LLMError):
    """Một lần gọi model vượt quá thời gian chờ."""

    code = "llm_timeout"


class LLMProviderError(LLMError):
    """Provider từ chối hoặc không xử lý được yêu cầu, ví dụ lỗi auth, quota hoặc 5xx."""

    code = "llm_provider_error"


class LLMRequestTooLarge(LLMProviderError):
    code = "llm_request_too_large"


class LLMRateLimited(LLMProviderError):
    code = "llm_rate_limited"

    def __init__(self, retry_after: float | None):
        super().__init__("LLM provider rate limit reached.")
        self.retry_after = retry_after


class LLMSchemaError(LLMError):
    """Output của model không đọc được hoặc không hợp lệ theo schema yêu cầu."""

    code = "llm_schema_error"

class ProposalRejected(Exception):
    """Output đúng schema nhưng vi phạm ràng buộc (ID lạ, excerpt không khớp...)."""


@dataclass(frozen=True)
class LLMRequest:
    task: str  # Ví dụ "planning", "screening", "reading".
    prompt_version: str
    system: str
    data: str  # JSON do backend dựng, được adapter truyền dưới dạng dữ liệu.
    max_output_tokens: int = 2000
    timeout_s: float = 60.0  # Giới hạn thời gian cho mỗi lần gọi.


@dataclass(frozen=True)
class LLMResult(Generic[T]):
    output: T
    model: str
    latency_ms: int


class LLMPort(Protocol):
    async def generate(self, request: LLMRequest, output_type: type[T]) -> LLMResult[T]:
        """Gọi model một lần và trả output đã validate theo output_type.

        Adapter áp dụng request.timeout_s và chuyển lỗi timeout, provider
        hoặc schema thành loại LLMError tương ứng.
        """
        ...


async def generate_with_retry(
    llm: LLMPort, request: LLMRequest, output_type: type[T], *, retries: int = 1
) -> LLMResult[T]:
    """Thử lại khi timeout hoặc sai schema, tối đa retries + 1 lần gọi.

    Lỗi provider và lỗi ngoài hợp đồng được truyền lên ngay. Khi hết lượt,
    lỗi của lần gọi cuối được truyền nguyên vẹn cho bên gọi.
    """
    if retries < 0:
        raise ValueError("retries must be non-negative")

    for _ in range(retries):
        try:
            return await llm.generate(request, output_type)
        except (LLMTimeoutError, LLMSchemaError):
            continue

    return await llm.generate(request, output_type)
