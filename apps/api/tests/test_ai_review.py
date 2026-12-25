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
from app.ai.cognition import CognitionService, read_cycle_audit
from app.ai.contracts import ModelResponse
from app.ai.router import ModelRouter
from app.database import SessionLocal
from app.main import app
from app.models import AgentProposalRecord, AgentProposalReviewRecord
from fastapi.testclient import TestClient


client = TestClient(app, headers={"Authorization": "Bearer ci-test-token-with-more-than-32-characters"})


class RoleAwareProvider:
    name = "review-test-provider"

    async def complete(self, request):
        role = request.model.removesuffix("-test-model")
        return ModelResponse(
            provider=self.name,
            model=request.model,
            content=json.dumps({
                "role": role,
                "summary": "Reviewed supplied simulated context.",
                "findings": [],
                "relevant_goal_ids": [],
                "plan_steps": [],
                "confidence": 0.8,
                "requires_human_review": True,
                "side_effects_allowed": False,
            }),
            request_id=f"review-test-{role}",
            finish_reason="stop",
            usage={},
        )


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


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def create_completed_proposal(entity_id):
    with SessionLocal() as db:
        result = asyncio.run(make_service().run_cycle(
            db, entity_id=entity_id, objective="Review a safe simulated observation"
        ))
    with SessionLocal() as db:
        return db.query(AgentProposalRecord).filter_by(
            entity_id=entity_id, cycle_id=result.cycle_id, status="completed"
        ).first().proposal_id


def reviewer(*permissions):
    return ReviewPrincipal(
        subject="human-reviewer-1",
        permissions=frozenset(permissions),
    )


def test_review_requires_explicit_review_permission():
    entity_id = create_life()
    proposal_id = create_completed_proposal(entity_id)
    with SessionLocal() as db:
        with pytest.raises(ReviewForbidden):
            review_proposal(
                db, entity_id=entity_id, proposal_id=proposal_id,
                decision="approved", reviewer=reviewer(),
            )


def test_review_decision_is_persisted_and_cannot_be_overwritten():
    entity_id = create_life()
    proposal_id = create_completed_proposal(entity_id)
    with SessionLocal() as db:
        event = review_proposal(
            db, entity_id=entity_id, proposal_id=proposal_id,
            decision="approved", reviewer=reviewer(REVIEW_PERMISSION),
            note="Reviewed against the supplied simulated scene.",
        )
        assert event.decision == "approved"
        assert event.reviewer_id == "human-reviewer-1"
        assert event.note.startswith("Reviewed")
        refreshed = db.get(AgentProposalRecord, proposal_id)
        assert refreshed.review_status == "approved"
        assert refreshed.reviewed_by == "human-reviewer-1"
        with pytest.raises(ReviewConflict):
            review_proposal(
                db, entity_id=entity_id, proposal_id=proposal_id,
                decision="rejected", reviewer=reviewer(REVIEW_PERMISSION),
            )
        events = db.query(AgentProposalReviewRecord).filter_by(
            proposal_id=proposal_id
        ).all()
        assert len(events) == 1
        assert events[0].decision == "approved"
        cycle_id = db.query(AgentProposalRecord).filter_by(
            proposal_id=proposal_id
        ).one().cycle_id
        audit = read_cycle_audit(db, entity_id=events[0].entity_id, cycle_id=cycle_id)
        assert audit is not None
        assert len(audit["reviews"]) == 1
        assert audit["reviews"][0]["reviewer_id"] == "human-reviewer-1"


def test_review_is_scoped_to_entity_and_approval_does_not_execute():
    entity_id = create_life()
    proposal_id = create_completed_proposal(entity_id)
    with SessionLocal() as db:
        with pytest.raises(ReviewNotFound):
            review_proposal(
                db, entity_id="another-entity", proposal_id=proposal_id,
                decision="approved", reviewer=reviewer(REVIEW_PERMISSION),
            )
        approved = review_proposal(
            db, entity_id=entity_id, proposal_id=proposal_id,
            decision="approved", reviewer=reviewer(REVIEW_PERMISSION),
        )
        assert approved.decision == "approved"
        proposal = db.get(AgentProposalRecord, proposal_id)
        assert proposal.proposal is not None
        assert proposal.review_status == "approved"
        assert proposal.status == "completed"
