from dataclasses import dataclass
from enum import Enum, StrEnum
from hashlib import sha256
import json
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class ApprovedEvidence:
    id: UUID
    excerpt: str


@dataclass(frozen=True)
class ApprovedEvidenceSnapshot:
    id: UUID
    plan_id: UUID
    evidence: tuple[ApprovedEvidence, ...]


class GateOutcome(StrEnum):
    NONE = "none"
    PENDING = "pending"
    APPROVED = "approved"
    REVISION = "revision_requested"
    REJECTED = "rejected"
    STALE = "stale"


@dataclass(frozen=True)
class GateView:
    outcome: GateOutcome
    approval_id: UUID | None
    snapshot_id: UUID | None
    plan_id: UUID | None
    decision_reason: str | None = None


class Decision(str, Enum):
    APPROVE = "approve"
    REQUEST_REVISION = "request_revision"
    REJECT = "reject"

    @property
    def status(self) -> str:
        return {
            self.APPROVE: "approved",
            self.REQUEST_REVISION: "revision_requested",
            self.REJECT: "rejected",
        }[self]


class ApprovalConflict(ValueError):
    """Yêu cầu duyệt không còn hợp lệ với trạng thái hiện tại."""


def content_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(canonical.encode("utf-8")).hexdigest()
