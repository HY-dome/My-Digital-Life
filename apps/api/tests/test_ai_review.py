import asyncio
import json

import pytest

from app.ai.review import (
    REVIEW_PERMISSION,
    ReviewConflict,
    ReviewForbidden,
    ReviewNotFound,
    ReviewPrincipal,
    review_proposal,
)
from app.ai.cognition import CognitionService
from app.ai.contracts import ModelResponse
from app.ai.router import ModelRouter
from app.database import SessionLocal
from app.models import AgentProposalRecord, AgentProposalReviewRecord

from test_ai_cognition import RoleAwareProvider, create_life


def make_service():
    provider = RoleAwareProvider()
    roles = ("perception", "memory", "planner", "safety", "reflection")
    return CognitionService(
        ModelRouter(
            providers={"test": provider},
            task_routes={role: "test" for role in roles},
        ),
        model_by_role={role: f"{role}-test-model" for role in roles},
    )


def create_completed_proposal(entity_id):
    with SessionLocal() as db:
        result = asyncio.run(make_service().run_cycle(
            db, entity_id=entity_id, objective="Review a safe simulated observation"
        ))
        return result.cycle_id


def reviewer(*permissions):
    return ReviewPrincipal(subject="human-reviewer-1", permissions=frozenset(permissions))


def test_review_requires_explicit_review_permission():
    entity_id = create_life()
    create_completed_proposal(entity_id)
    with SessionLocal() as db:
        proposal = db.query(AgentProposalRecord).filter_by(entity_id=entity_id).first()
        with pytest.raises(ReviewForbidden):
            review_proposal(
                db, entity_id=entity_id, proposal_id=proposal.proposal_id,
                decision="approved", reviewer=reviewer(),
            )


def test_review_decision_is_persisted_and_cannot_be_overwritten():
    entity_id = create_life()
    create_completed_proposal(entity_id)
    with SessionLocal() as db:
        proposal = db.query(AgentProposalRecord).filter_by(entity_id=entity_id).first()
        event = review_proposal(
            db, entity_id=entity_id, proposal_id=proposal.proposal_id,
            decision="approved", reviewer=reviewer(REVIEW_PERMISSION),
            note="Reviewed against the supplied simulated scene.",
        )
        assert event.decision == "approved"
        assert event.reviewer_id == "human-reviewer-1"
        assert event.note.startswith("Reviewed")
        refreshed = db.get(AgentProposalRecord, proposal.proposal_id)
        assert refreshed.review_status == "approved"
        assert refreshed.reviewed_by == "human-reviewer-1"
        with pytest.raises(ReviewConflict):
            review_proposal(
                db, entity_id=entity_id, proposal_id=proposal.proposal_id,
                decision="rejected", reviewer=reviewer(REVIEW_PERMISSION),
            )
        events = db.query(AgentProposalReviewRecord).filter_by(proposal_id=proposal.proposal_id).all()
        assert len(events) == 1
        assert events[0].decision == "approved"


def test_review_is_scoped_to_entity_and_approval_does_not_execute():
    entity_id = create_life()
    create_completed_proposal(entity_id)
    with SessionLocal() as db:
        proposal = db.query(AgentProposalRecord).filter_by(entity_id=entity_id).first()
        with pytest.raises(ReviewNotFound):
            review_proposal(
                db, entity_id="another-entity", proposal_id=proposal.proposal_id,
                decision="approved", reviewer=reviewer(REVIEW_PERMISSION),
            )
        approved = review_proposal(
            db, entity_id=entity_id, proposal_id=proposal.proposal_id,
            decision="approved", reviewer=reviewer(REVIEW_PERMISSION),
        )
        assert approved.decision == "approved"
        assert proposal.proposal is not None
        assert proposal.review_status == "approved"
