from enum import Enum
from hashlib import sha256
import json
from typing import Any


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
