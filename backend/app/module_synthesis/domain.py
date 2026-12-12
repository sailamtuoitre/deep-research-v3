from collections.abc import Mapping, Sequence
from uuid import UUID


class SynthesisConflict(ValueError):
    pass


def verify_claim(text: str, evidence_ids: Sequence[UUID], excerpts: Mapping[UUID, str]) -> None:
    # Exact excerpts preserve the wording and context reviewed at A2.
    if not evidence_ids or any(excerpts.get(item_id) != text for item_id in evidence_ids):
        raise SynthesisConflict("Each empirical result must match its cited A2 excerpts verbatim.")
