from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ApprovalDecision, ApprovalRequest, ApprovalSnapshot


def list_requests(db: Session, run_id: UUID, *, gate: str = "A1") -> list[ApprovalRequest]:
    stmt = (
        select(ApprovalRequest)
        .where(ApprovalRequest.run_id == run_id, ApprovalRequest.gate == gate)
        .order_by(ApprovalRequest.created_at, ApprovalRequest.id)
    )
    return list(db.scalars(stmt))


def find_latest_request(db: Session, run_id: UUID, *, gate: str) -> ApprovalRequest | None:
    return db.scalar(
        select(ApprovalRequest)
        .join(ApprovalSnapshot, ApprovalSnapshot.id == ApprovalRequest.snapshot_id)
        .where(ApprovalRequest.run_id == run_id, ApprovalRequest.gate == gate)
        .order_by(
            ApprovalSnapshot.plan_version.desc(),
            ApprovalSnapshot.run_state_version.desc(),
            ApprovalRequest.created_at.desc(),
            ApprovalRequest.id.desc(),
        )
        .limit(1)
    )


def find_pending(db: Session, run_id: UUID, *, gate: str = "A1") -> ApprovalRequest | None:
    stmt = select(ApprovalRequest).where(
        ApprovalRequest.run_id == run_id,
        ApprovalRequest.gate == gate,
        ApprovalRequest.status == "pending",
    )
    return db.scalars(stmt).one_or_none()


def find_approved_snapshot(
    db: Session, *, run_id: UUID, plan_id: UUID,
) -> ApprovalSnapshot | None:
    stmt = (
        select(ApprovalSnapshot)
        .join(ApprovalRequest, ApprovalRequest.snapshot_id == ApprovalSnapshot.id)
        .where(
            ApprovalRequest.run_id == run_id, ApprovalRequest.gate == "A1",
            ApprovalRequest.status == "approved", ApprovalSnapshot.plan_id == plan_id,
        )
        .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id)
        .limit(1)
    )
    return db.scalar(stmt)


def insert_request(
    db: Session, *, run_id: UUID, plan_id: UUID, plan_version: int,
    run_state_version: int, payload: dict[str, Any], digest: str, gate: str = "A1",
) -> ApprovalRequest:
    row = ApprovalRequest(
        run_id=run_id, gate=gate, status="pending",
        snapshot=ApprovalSnapshot(
            plan_id=plan_id, plan_version=plan_version, run_state_version=run_state_version,
            payload=payload, content_hash=digest,
        ),
    )
    db.add(row)
    db.flush()
    return row


def find_request(db: Session, approval_id: UUID) -> ApprovalRequest | None:
    stmt = select(ApprovalRequest).where(
        ApprovalRequest.id == approval_id
    ).execution_options(populate_existing=True)
    return db.scalars(stmt).one_or_none()


def find_decision(db: Session, approval_id: UUID) -> ApprovalDecision | None:
    stmt = select(ApprovalDecision).where(ApprovalDecision.approval_request_id == approval_id)
    return db.scalars(stmt).one_or_none()


def insert_decision(
    db: Session, *, approval_id: UUID, actor_id: UUID, decision: str, reason: str | None,
) -> ApprovalDecision:
    row = ApprovalDecision(
        approval_request_id=approval_id, actor_id=actor_id, decision=decision, reason=reason,
    )
    db.add(row)
    db.flush()
    return row


def find_evidence_request(
    db: Session, *, run_id: UUID, digest: str, run_state_version: int,
) -> ApprovalRequest | None:
    return db.scalar(
        select(ApprovalRequest)
        .join(ApprovalSnapshot, ApprovalSnapshot.id == ApprovalRequest.snapshot_id)
        .where(
            ApprovalRequest.run_id == run_id, ApprovalRequest.gate == "A2",
            ApprovalRequest.status != "superseded", ApprovalSnapshot.content_hash == digest,
            ApprovalSnapshot.run_state_version == run_state_version,
        )
        .limit(1)
    )
