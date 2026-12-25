"""Internal, permission-gated human review for agent proposals.

This module is deliberately not exposed as an HTTP route. The caller must supply
a principal established by a future authentication/authorization boundary.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AgentProposalRecord, AgentProposalReviewRecord


ReviewDecision = Literal["approved", "rejected"]
REVIEW_PERMISSION = "agent_proposals:review"


class ReviewError(Exception):
    """Base class for safe review workflow errors."""


class ReviewNotFound(ReviewError):
    pass


class ReviewForbidden(ReviewError):
    pass


class ReviewConflict(ReviewError):
    pass


@dataclass(frozen=True)
class ReviewPrincipal:
    """Identity and permissions resolved by a trusted authentication layer."""

    subject: str
    permissions: frozenset[str]


def review_proposal(
    db: Session,
    *,
    entity_id: str,
    proposal_id: str,
    decision: ReviewDecision,
    reviewer: ReviewPrincipal,
    note: str = "",
) -> AgentProposalReviewRecord:
    """Record one final human decision; approval never triggers execution."""
    if not reviewer.subject.strip() or len(reviewer.subject) > 128:
        raise ValueError("reviewer subject must contain 1 to 128 characters")
    if REVIEW_PERMISSION not in reviewer.permissions:
        raise ReviewForbidden("reviewer lacks agent_proposals:review permission")
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be approved or rejected")
    if len(note) > 4000:
        raise ValueError("review note exceeds the 4000-character limit")

    proposal = db.scalar(
        select(AgentProposalRecord)
        .where(
            AgentProposalRecord.proposal_id == proposal_id,
            AgentProposalRecord.entity_id == entity_id,
        )
        .with_for_update()
    )
    if proposal is None:
        raise ReviewNotFound("proposal was not found for this entity")
    if proposal.status != "completed" or proposal.proposal is None:
        raise ReviewConflict("only completed proposals can be reviewed")
    if proposal.review_status != "pending":
        raise ReviewConflict("proposal already has a final review decision")

    event = AgentProposalReviewRecord(
        review_id=str(uuid4()),
        proposal_id=proposal_id,
        entity_id=entity_id,
        reviewer_id=reviewer.subject,
        decision=decision,
        note=note.strip(),
        created_at=datetime.now(timezone.utc),
    )
    proposal.review_status = decision
    proposal.reviewed_by = reviewer.subject
    proposal.review_note = note.strip()
    proposal.reviewed_at = event.created_at
    db.add(event)
    db.commit()
    db.refresh(event)
    return event
