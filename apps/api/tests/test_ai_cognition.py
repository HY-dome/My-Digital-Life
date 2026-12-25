import asyncio
import json

from app.ai.cognition import CognitionService, read_cycle_audit
from app.ai.agents import AgentProposal
from pydantic import ValidationError
from app.ai.contracts import ModelResponse
from app.ai.router import ModelRouter
from app.database import SessionLocal
from app.models import AgentCycleRecord, AgentProposalRecord
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app, headers={"Authorization": "Bearer ci-test-token-with-more-than-32-characters"})


class RoleAwareProvider:
    name = "role-aware-test"

    async def complete(self, request):
        selected = request.model.removesuffix("-test-model")
        if selected not in {"perception", "memory", "planner", "safety", "reflection"}:
            raise AssertionError("role missing from configured test model")
        return ModelResponse(
            provider=self.name,
            model=request.model,
            content=json.dumps({
                "role": selected,
                "summary": f"{selected} reviewed supplied context only.",
                "findings": [],
                "relevant_goal_ids": [],
                "plan_steps": [],
                "confidence": 0.75,
                "requires_human_review": True,
                "side_effects_allowed": False,
            }),
            request_id=f"test-{selected}",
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


def test_cognition_cycle_uses_persisted_context_and_runs_safety_last():
    entity_id = create_life()
    client.post(
        f"/api/v1/life/{entity_id}/memories",
        json={
            "memory_type": "episodic",
            "memory_tier": "long_term",
            "content": "The garden path was clear.",
            "importance": 0.9,
        },
    )
    client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Explore the garden", "category": "exploration"},
    )

    with SessionLocal() as db:
        result = asyncio.run(make_service().run_cycle(
            db,
            entity_id=entity_id,
            objective="Explore the garden safely",
            observations={"scene": "garden", "path_clear": True},
        ))

    assert [run.proposal.role for run in result.runs] == [
        "perception", "memory", "planner", "safety"
    ]
    assert result.context_snapshot["relevant_memories"]
    assert result.context_snapshot["candidate_goals"]
    assert result.requires_human_review is True
    assert result.side_effects_performed is False
    assert all(run.proposal.side_effects_allowed is False for run in result.runs)
    assert result.cycle_id
    with SessionLocal() as db:
        cycle = db.get(AgentCycleRecord, result.cycle_id)
        proposals = db.query(AgentProposalRecord).filter_by(cycle_id=result.cycle_id).order_by(AgentProposalRecord.ordinal).all()
        assert cycle is not None and cycle.status == "completed"
        assert len(proposals) == 4
        assert all(item.review_status == "pending" for item in proposals)
        assert all(item.provider == "role-aware-test" for item in proposals)
        assert all(item.duration_ms is not None for item in proposals)
        assert proposals[-1].role == "safety"
        audit = read_cycle_audit(db, entity_id=entity_id, cycle_id=result.cycle_id)
        assert audit is not None and len(audit["proposals"]) == 4
        assert read_cycle_audit(db, entity_id="wrong-entity", cycle_id=result.cycle_id) is None


def test_reflection_requires_a_supplied_outcome():
    entity_id = create_life()
    service = make_service()
    with SessionLocal() as db:
        without_outcome = asyncio.run(service.run_cycle(
            db, entity_id=entity_id, objective="Wait safely"
        ))
    assert "reflection" not in [run.proposal.role for run in without_outcome.runs]

    with SessionLocal() as db:
        with_outcome = asyncio.run(service.run_cycle(
            db,
            entity_id=entity_id,
            objective="Review a completed simulated step",
            outcome={"status": "completed", "result": "No collision"},
        ))
    assert [run.proposal.role for run in with_outcome.runs][-1] == "reflection"


def test_cognition_cycle_rejects_oversized_or_non_json_observations():
    entity_id = create_life()
    service = make_service()
    with SessionLocal() as db:
        try:
            asyncio.run(service.run_cycle(
                db, entity_id=entity_id, objective="Observe",
                observations={"payload": "x" * 8_001},
            ))
        except ValueError as error:
            assert "8000-character" in str(error)
        else:
            raise AssertionError("oversized observations must be rejected")

    with SessionLocal() as db:
        try:
            asyncio.run(service.run_cycle(
                db, entity_id=entity_id, objective="Observe",
                observations={"unsupported": object()},
            ))
        except ValueError as error:
            assert "JSON-serializable" in str(error)
        else:
            raise AssertionError("non-JSON observations must be rejected")



def test_failed_cognition_cycle_keeps_completed_proposals_and_failure_reason():
    class FailingProvider(RoleAwareProvider):
        async def complete(self, request):
            if request.model == "memory-test-model":
                raise RuntimeError("simulated provider outage")
            return await super().complete(request)

    provider = FailingProvider()
    roles = ("perception", "memory", "planner", "safety")
    service = CognitionService(
        ModelRouter(
            providers={"test": provider},
            task_routes={role: "test" for role in roles},
        ),
        model_by_role={role: f"{role}-test-model" for role in roles},
    )
    entity_id = create_life()
    with SessionLocal() as db:
        try:
            asyncio.run(service.run_cycle(
                db, entity_id=entity_id, objective="Observe and assess"
            ))
        except RuntimeError as error:
            assert "simulated provider outage" in str(error)
        else:
            raise AssertionError("provider failure must be surfaced")

    with SessionLocal() as db:
        cycle = db.query(AgentCycleRecord).filter_by(entity_id=entity_id).one()
        proposals = db.query(AgentProposalRecord).filter_by(cycle_id=cycle.cycle_id).all()
        assert cycle.status == "failed"
        assert "role=memory" in cycle.error
        assert "details_redacted=true" in cycle.error
        assert [item.role for item in proposals] == ["perception", "memory"]
        assert [item.status for item in proposals] == ["completed", "failed"]
        assert proposals[1].review_status == "not_applicable"
        assert proposals[0].review_status == "pending"


def test_agent_proposals_accept_only_supported_planning_actions():
    base = {
        "role": "planner",
        "summary": "A bounded proposal.",
        "requires_human_review": True,
        "side_effects_allowed": False,
    }
    valid = AgentProposal.model_validate({
        **base,
        "plan_steps": [{"action": "WALK", "description": "Move one step."}],
    })
    assert valid.plan_steps[0].action == "WALK"

    try:
        AgentProposal.model_validate({
            **base,
            "plan_steps": [{"action": "DELETE_DATABASE", "description": "Unsafe action."}],
        })
    except ValidationError as error:
        assert "action" in str(error)
    else:
        raise AssertionError("unsupported agent actions must be rejected")
