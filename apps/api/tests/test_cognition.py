from fastapi.testclient import TestClient
from uuid import uuid4

from app.main import app
from app.ai.auth import create_access_token
from app.database import SessionLocal
from app.models import AgentCycleRecord, AgentProposalRecord, AgentProposalReviewRecord, LifeRecord, MemoryRecord, PlanExecutionRecord, PlanRecord, PlanReviewRecord, PlanStepRecord, UserRecord, UserSessionRecord

client = TestClient(app, headers={"Authorization": "Bearer ci-test-token-with-more-than-32-characters"})


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def test_goal_lifecycle_and_terminal_state():
    entity_id = create_life()
    created = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={
            "title": "Explore the nearby forest",
            "description": "Map safe paths and notable locations.",
            "category": "exploration",
            "priority": 0.8,
        },
    )
    assert created.status_code == 200
    goal = created.json()
    assert goal["status"] == "proposed"
    assert goal["progress"] == 0.0

    activated = client.patch(
        f"/api/v1/life/{entity_id}/goals/{goal['goal_id']}",
        json={"status": "active", "progress": 0.25},
    )
    assert activated.status_code == 200
    assert activated.json()["status"] == "active"

    completed = client.patch(
        f"/api/v1/life/{entity_id}/goals/{goal['goal_id']}",
        json={"status": "completed"},
    )
    assert completed.status_code == 200
    assert completed.json()["progress"] == 1.0

    invalid = client.patch(
        f"/api/v1/life/{entity_id}/goals/{goal['goal_id']}",
        json={"status": "active"},
    )
    assert invalid.status_code == 409


def test_plan_is_persisted_as_draft_and_requires_approval():
    entity_id = create_life()
    goal = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Learn the local environment", "category": "learning"},
    ).json()

    created = client.post(
        f"/api/v1/life/{entity_id}/plans",
        json={
            "title": "Initial exploration plan",
            "rationale": "Gather basic environmental knowledge.",
            "goal_id": goal["goal_id"],
            "confidence": 0.7,
            "steps": [
                {"action": "OBSERVE", "description": "Inspect the surrounding area."},
                {"action": "WALK", "description": "Move along a safe path."},
                {"action": "RECALL_MEMORY", "description": "Review prior observations."},
            ],
        },
    )
    assert created.status_code == 200
    plan = created.json()
    assert plan["status"] == "draft"
    assert plan["approval_required"] is True
    assert all(step["requires_approval"] is True for step in plan["steps"])
    assert [step["ordinal"] for step in plan["steps"]] == [0, 1, 2]
    assert all(step["status"] == "pending" for step in plan["steps"])

    listed = client.get(f"/api/v1/life/{entity_id}/plans", params={"status": "draft"})
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_plan_rejects_foreign_goal_and_unsupported_action():
    first_life = create_life()
    second_life = create_life()
    goal = client.post(
        f"/api/v1/life/{first_life}/goals",
        json={"title": "Private goal"},
    ).json()

    foreign_goal = client.post(
        f"/api/v1/life/{second_life}/plans",
        json={
            "title": "Invalid plan",
            "goal_id": goal["goal_id"],
            "steps": [{"action": "WALK"}],
        },
    )
    assert foreign_goal.status_code == 404

    unsupported = client.post(
        f"/api/v1/life/{second_life}/plans",
        json={
            "title": "Unsupported plan",
            "steps": [{"action": "REMOTE_DEVICE_CONTROL"}],
        },
    )
    assert unsupported.status_code == 422


def test_drive_state_updates_are_bounded_and_auditable():
    entity_id = create_life()
    initial = client.get(f"/api/v1/life/{entity_id}/drives")
    assert initial.status_code == 200
    assert initial.json()["energy_need"] == 0.2
    assert initial.json()["curiosity_drive"] == 0.5
    assert initial.json()["revision"] == 0

    updated = client.patch(
        f"/api/v1/life/{entity_id}/drives",
        json={
            "energy_need": 0.7,
            "curiosity_drive": 0.9,
            "reason": "A simulated exploration event increased fatigue and curiosity.",
            "source": "simulation",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["energy_need"] == 0.7
    assert updated.json()["curiosity_drive"] == 0.9
    assert updated.json()["revision"] == 1

    events = client.get(f"/api/v1/life/{entity_id}/drives/events")
    assert events.status_code == 200
    assert len(events.json()) == 1
    assert events.json()[0]["source"] == "simulation"
    assert events.json()[0]["changes"] == {"energy_need": 0.7, "curiosity_drive": 0.9}


def test_drive_state_rejects_out_of_range_and_null_values():
    entity_id = create_life()
    outside = client.patch(
        f"/api/v1/life/{entity_id}/drives",
        json={"safety_need": 1.5, "reason": "invalid range"},
    )
    assert outside.status_code == 422

    null_value = client.patch(
        f"/api/v1/life/{entity_id}/drives",
        json={"safety_need": None, "reason": "null is not a drive update"},
    )
    assert null_value.status_code == 422


def test_goal_recommendations_follow_drives_and_explain_scores():
    entity_id = create_life()
    exploration = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Explore", "category": "exploration", "priority": 0.2},
    ).json()
    survival = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Find shelter", "category": "survival", "priority": 0.2},
    ).json()
    social = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Contact a friend", "category": "social", "priority": 0.2},
    ).json()

    client.patch(
        f"/api/v1/life/{entity_id}/drives",
        json={
            "curiosity_drive": 0.95,
            "competence_drive": 0.8,
            "reason": "Simulated discovery increased exploration motivation.",
            "source": "simulation",
        },
    )
    ranked = client.get(f"/api/v1/life/{entity_id}/goals/recommendations")
    assert ranked.status_code == 200
    assert ranked.json()[0]["goal"]["goal_id"] == exploration["goal_id"]
    assert ranked.json()[0]["drive_revision"] == 1
    assert "65% weighted drive alignment" in ranked.json()[0]["rationale"]
    assert ranked.json()[0]["factors"]["curiosity_drive"] == 0.95

    client.patch(
        f"/api/v1/life/{entity_id}/drives",
        json={
            "safety_need": 1.0,
            "energy_need": 1.0,
            "curiosity_drive": 0.05,
            "competence_drive": 0.1,
            "reason": "Simulated danger and fatigue require safety-first behavior.",
            "source": "simulation",
        },
    )
    ranked_again = client.get(f"/api/v1/life/{entity_id}/goals/recommendations")
    assert ranked_again.status_code == 200
    assert ranked_again.json()[0]["goal"]["goal_id"] == survival["goal_id"]
    assert all(item["goal"]["status"] in {"proposed", "active"} for item in ranked_again.json())
    assert all(item["score"] >= 0.0 and item["score"] <= 1.0 for item in ranked_again.json())
    assert social["goal_id"] in {item["goal"]["goal_id"] for item in ranked_again.json()}


def test_goal_recommendations_exclude_paused_and_completed_goals():
    entity_id = create_life()
    goal = client.post(
        f"/api/v1/life/{entity_id}/goals",
        json={"title": "Temporary task"},
    ).json()
    client.patch(
        f"/api/v1/life/{entity_id}/goals/{goal['goal_id']}",
        json={"status": "paused"},
    )
    ranked = client.get(f"/api/v1/life/{entity_id}/goals/recommendations")
    assert ranked.status_code == 200
    assert ranked.json() == []



def test_cognition_api_requires_explicit_agent_model_configuration(monkeypatch):
    entity_id = create_life()
    monkeypatch.delenv("AI_AGENT_MODELS_JSON", raising=False)
    response = client.post(
        f"/api/v1/life/{entity_id}/cognition/cycles",
        json={"objective": "Observe the room", "observations": {"scene": "room"}},
    )
    assert response.status_code == 503
    assert "AI_AGENT_MODELS_JSON" in response.json()["detail"]


def test_cognition_audit_api_is_scoped_to_life_owner():
    entity_id = create_life()
    missing = client.get(
        f"/api/v1/life/{entity_id}/cognition/cycles/not-a-cycle"
    )
    assert missing.status_code == 404
    other_entity = create_life()
    cross_entity = client.get(
        f"/api/v1/life/{other_entity}/cognition/cycles/not-a-cycle"
    )
    assert cross_entity.status_code == 404


def test_cognition_api_runs_and_persists_auditable_agent_cycle(monkeypatch):
    import json
    from app.ai.contracts import ModelResponse
    from app.ai.router import ModelRouter

    class Provider:
        name = "api-cognition-test"
        requests = []

        async def complete(self, request):
            self.requests.append(request)
            role = request.model.removesuffix("-test")
            return ModelResponse(
                provider=self.name,
                model=request.model,
                content=json.dumps({
                    "role": role,
                    "summary": f"{role} checked supplied context.",
                    "findings": [],
                    "relevant_goal_ids": [],
                    "plan_steps": (
                        [{"action": "OBSERVE", "description": "Inspect the simulated scene.", "parameters": {}},
                         {"action": "WAIT", "description": "Wait for the next observation.", "parameters": {}}]
                        if role == "planner" else []
                    ),
                    "confidence": 0.8,
                    "requires_human_review": True,
                    "side_effects_allowed": False,
                }),
                request_id=f"api-{role}",
                finish_reason="stop",
                usage={},
            )

    roles = ("perception", "memory", "planner", "safety", "reflection")
    monkeypatch.setenv(
        "AI_AGENT_MODELS_JSON",
        json.dumps({role: f"{role}-test" for role in roles}),
    )
    router = ModelRouter(
        providers={"test": Provider()},
        task_routes={role: "test" for role in roles},
    )
    monkeypatch.setattr("app.main.build_router_from_environment", lambda: router)

    entity_id = create_life()
    response = client.post(
        f"/api/v1/life/{entity_id}/cognition/cycles",
        json={
            "objective": "Review a completed safe simulation step",
            "observations": {"scene": "test-room"},
            "outcome": {"status": "completed", "result": "no hazard"},
        },
    )
    assert response.status_code == 200
    cycle = response.json()
    assert cycle["status"] == "completed"
    assert [item["proposal"]["role"] for item in cycle["runs"]] == list(roles)
    assert cycle["requires_human_review"] is True
    assert cycle["side_effects_performed"] is False
    assert cycle["deterministic_safety_review"]["schema"] == "digital-life.cognition-action-safety.v1"
    assert cycle["deterministic_safety_review"]["decision"] == "cleared_for_owner_review"
    assert cycle["deterministic_safety_review"]["execution_authorized"] is False
    assert cycle["context_snapshot"]["deterministic_safety_review"]["decision"] == "cleared_for_owner_review"
    safety_request = next(item for item in router.providers["test"].requests if item.model == "safety-test")
    assert "deterministic_safety_review" in safety_request.messages[1].content
    assert "cleared_for_owner_review" in safety_request.messages[1].content

    audit = client.get(
        f"/api/v1/life/{entity_id}/cognition/cycles/{cycle['cycle_id']}"
    )
    assert audit.status_code == 200
    assert len(audit.json()["proposals"]) == 5
    assert all(item["review_status"] == "pending" for item in audit.json()["proposals"])
    assert audit.json()["deterministic_safety_review"]["decision"] == "cleared_for_owner_review"



def test_cognition_proposal_review_is_owner_scoped_and_never_executes():
    with SessionLocal() as db:
        owner = UserRecord(
            user_id=str(uuid4()),
            username=f"review-{uuid4()}",
            password_hash="test-only",
            is_active=True,
        )
        life = LifeRecord(
            entity_id=str(uuid4()),
            owner_user_id=owner.user_id,
        )
        cycle = AgentCycleRecord(
            cycle_id=str(uuid4()),
            entity_id=life.entity_id,
            objective="Review a proposed action",
            status="completed",
            context_snapshot={},
            observations={},
            outcome={},
        )
        proposal = AgentProposalRecord(
            proposal_id=str(uuid4()),
            cycle_id=cycle.cycle_id,
            entity_id=life.entity_id,
            ordinal=0,
            role="planner",
            status="completed",
            proposal={
                "role": "planner",
                "summary": "Suggest a harmless observation.",
                "plan_steps": [],
                "requires_human_review": True,
                "side_effects_allowed": False,
            },
            review_status="pending",
        )
        db.add_all([owner, life, cycle, proposal])
        db.commit()
        token, expires_at, session_id = create_access_token(owner.user_id)
        db.add(UserSessionRecord(
            session_id=session_id,
            user_id=owner.user_id,
            expires_at=expires_at,
            revoked=False,
        ))
        db.commit()

    from fastapi.testclient import TestClient
    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    entity_id = life.entity_id
    proposal_id = proposal.proposal_id
    cycle_id = cycle.cycle_id

    admin_review = client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{proposal_id}/review",
        json={"decision": "approved"},
    )
    assert admin_review.status_code == 403

    approved = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{proposal_id}/review",
        json={"decision": "approved", "note": "Reviewed by the owner."},
    )
    assert approved.status_code == 200
    assert approved.json()["decision"] == "approved"
    assert approved.json()["side_effects_performed"] is False
    assert approved.json()["plan_created"] is False

    duplicate = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{proposal_id}/review",
        json={"decision": "rejected"},
    )
    assert duplicate.status_code == 409

    audit = owner_client.get(
        f"/api/v1/life/{entity_id}/cognition/cycles/{cycle_id}"
    )
    assert audit.status_code == 200
    assert audit.json()["proposals"][0]["review_status"] == "approved"
    assert len(audit.json()["reviews"]) == 1

    with SessionLocal() as db:
        stored = db.get(AgentProposalRecord, proposal_id)
        assert stored.review_status == "approved"
        assert stored.executed_at is None
        assert db.query(AgentProposalReviewRecord).filter_by(proposal_id=proposal_id).count() == 1



def test_cognition_proposal_conversion_requires_planner_and_safety_approval():
    from app.ai.cognition_safety import cognition_proposal_sha256
    with SessionLocal() as db:
        owner = UserRecord(
            user_id=str(uuid4()),
            username=f"plan-review-{uuid4()}",
            password_hash="test-only",
            is_active=True,
        )
        life = LifeRecord(entity_id=str(uuid4()), owner_user_id=owner.user_id)
        cycle = AgentCycleRecord(
            cycle_id=str(uuid4()),
            entity_id=life.entity_id,
            objective="Plan a safe simulated observation",
            status="completed",
            context_snapshot={},
            observations={},
            outcome={},
        )
        planner = AgentProposalRecord(
            proposal_id=str(uuid4()),
            cycle_id=cycle.cycle_id,
            entity_id=life.entity_id,
            ordinal=0,
            role="planner",
            status="completed",
            proposal={
                "role": "planner",
                "summary": "Observe the room",
                "findings": [],
                "relevant_goal_ids": [],
                "plan_steps": [
                    {"action": "OBSERVE", "description": "Inspect the simulated room.", "parameters": {}},
                    {"action": "WAIT", "description": "Wait for the next observation.", "parameters": {}},
                ],
                "confidence": 0.8,
                "requires_human_review": True,
                "side_effects_allowed": False,
            },
            review_status="pending",
        )
        safety = AgentProposalRecord(
            proposal_id=str(uuid4()),
            cycle_id=cycle.cycle_id,
            entity_id=life.entity_id,
            ordinal=1,
            role="safety",
            status="completed",
            proposal={
                "role": "safety",
                "summary": "No unsafe physical action proposed.",
                "findings": [],
                "relevant_goal_ids": [],
                "plan_steps": [],
                "confidence": 0.9,
                "requires_human_review": True,
                "side_effects_allowed": False,
            },
            review_status="pending",
        )
        db.add_all([owner, life, cycle, planner, safety])
        db.commit()
        token, expires_at, session_id = create_access_token(owner.user_id)
        db.add(UserSessionRecord(
            session_id=session_id,
            user_id=owner.user_id,
            expires_at=expires_at,
            revoked=False,
        ))
        db.commit()

    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    entity_id = life.entity_id
    planner_id = planner.proposal_id
    safety_id = safety.proposal_id
    cycle_id = cycle.cycle_id
    proposal_sha256 = cognition_proposal_sha256(planner.proposal)

    planner_review = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{planner_id}/review",
        json={"decision": "approved"},
    )
    assert planner_review.status_code == 200

    blocked = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{planner_id}/plan"
    )
    assert blocked.status_code == 409

    safety_review = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{safety_id}/review",
        json={"decision": "approved"},
    )
    assert safety_review.status_code == 200

    # LLM approvals alone cannot create a plan without the deterministic gate.
    missing_gate = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{planner_id}/plan"
    )
    assert missing_gate.status_code == 409

    with SessionLocal() as db:
        stored_cycle = db.get(AgentCycleRecord, cycle_id)
        stored_cycle.context_snapshot = {
            "deterministic_safety_review": {
                "schema": "digital-life.cognition-action-safety.v1",
                "decision": "cleared_for_owner_review",
                "proposal_sha256": "0" * 64,
                "plan_creation_authorized": True,
                "execution_authorized": False,
                "blockers": [],
                "missing_evidence": [],
            }
        }
        db.commit()

    mismatched_digest = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{planner_id}/plan"
    )
    assert mismatched_digest.status_code == 409

    with SessionLocal() as db:
        stored_cycle = db.get(AgentCycleRecord, cycle_id)
        stored_cycle.context_snapshot = {
            "deterministic_safety_review": {
                "schema": "digital-life.cognition-action-safety.v1",
                "decision": "blocked",
                "proposal_sha256": proposal_sha256,
                "plan_creation_authorized": False,
                "execution_authorized": False,
                "blockers": ["body_balance_not_stable"],
                "missing_evidence": [],
            }
        }
        db.commit()

    blocked_by_deterministic_review = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{planner_id}/plan"
    )
    assert blocked_by_deterministic_review.status_code == 409

    with SessionLocal() as db:
        stored_cycle = db.get(AgentCycleRecord, cycle_id)
        stored_cycle.context_snapshot = {
            "deterministic_safety_review": {
                "schema": "digital-life.cognition-action-safety.v1",
                "decision": "cleared_for_owner_review",
                "proposal_sha256": proposal_sha256,
                "plan_creation_authorized": True,
                "execution_authorized": False,
                "blockers": [],
                "missing_evidence": [],
            }
        }
        db.commit()

    converted = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{planner_id}/plan"
    )
    assert converted.status_code == 200
    plan = converted.json()
    assert plan["status"] == "draft"
    assert plan["approval_required"] is True
    assert plan["source_proposal_id"] == planner_id
    assert [step["action"] for step in plan["steps"]] == ["OBSERVE", "WAIT"]
    assert all(step["requires_approval"] is True for step in plan["steps"])

    duplicate = owner_client.post(
        f"/api/v1/life/{entity_id}/cognition/proposals/{planner_id}/plan"
    )
    assert duplicate.status_code == 409

    with SessionLocal() as db:
        stored = db.query(PlanRecord).filter_by(source_proposal_id=planner_id).one()
        assert stored.status == "draft"
        assert stored.approval_required is True
        assert stored.source_proposal_id == planner_id


def test_structured_observation_is_persisted_with_provenance_and_uncertainty():
    entity_id = create_life()
    response = client.post(
        f"/api/v1/life/{entity_id}/observations",
        json={
            "modality": "vision",
            "content": "A chair is visible near the east wall.",
            "source": "camera-front",
            "observed_at": "2026-12-25T12:00:00Z",
            "confidence": 0.72,
            "uncertainty": "Object identity and distance are approximate.",
            "details": {"label": "chair", "estimated_distance_m": 2.4},
        },
    )
    assert response.status_code == 200
    memory = response.json()
    assert memory["memory_type"] == "episodic"
    assert memory["memory_tier"] == "long_term"
    assert memory["confidence"] == 0.72
    assert memory["source"] == "observation:camera-front"
    assert memory["context"]["schema"] == "digital-life.observation.v1"
    assert memory["context"]["modality"] == "vision"
    assert memory["context"]["evidence_status"] == "unverified_observation"
    assert memory["context"]["uncertainty"] == "Object identity and distance are approximate."

    listed = client.get(
        f"/api/v1/life/{entity_id}/memories",
        params={"memory_type": "episodic", "query": "chair"},
    )
    assert listed.status_code == 200
    assert any(item["memory_id"] == memory["memory_id"] for item in listed.json())

    from app.ai.context import build_cognition_context
    with SessionLocal() as db:
        snapshot = build_cognition_context(
            db, entity_id=entity_id, objective="chair near east wall"
        )
    recalled = next(
        item for item in snapshot["relevant_memories"]
        if item["memory_id"] == memory["memory_id"]
    )
    assert recalled["source"] == "observation:camera-front"
    assert recalled["context"]["uncertainty"] == "Object identity and distance are approximate."
    assert recalled["context"]["evidence_status"] == "unverified_observation"


def test_structured_observation_rejects_naive_time_and_unknown_fields():
    entity_id = create_life()
    naive_time = client.post(
        f"/api/v1/life/{entity_id}/observations",
        json={
            "modality": "audio",
            "content": "A sound was detected.",
            "source": "microphone",
            "observed_at": "2026-12-25T12:00:00",
        },
    )
    assert naive_time.status_code == 422

    unknown_field = client.post(
        f"/api/v1/life/{entity_id}/observations",
        json={
            "modality": "audio",
            "content": "A sound was detected.",
            "source": "microphone",
            "unreviewed_truth": True,
        },
    )
    assert unknown_field.status_code == 422

    oversized_details = client.post(
        f"/api/v1/life/{entity_id}/observations",
        json={
            "modality": "vision",
            "content": "An observation.",
            "source": "camera-front",
            "details": {"payload": "x" * 4100},
        },
    )
    assert oversized_details.status_code == 422


def test_plan_review_is_owner_scoped_one_time_and_never_executes():
    with SessionLocal() as db:
        owner = UserRecord(user_id=str(uuid4()), username=f"plan-owner-{uuid4()}", password_hash="test-only", is_active=True)
        life = LifeRecord(entity_id=str(uuid4()), owner_user_id=owner.user_id)
        plan = PlanRecord(
            plan_id=str(uuid4()), entity_id=life.entity_id, title="Owner reviewed observation",
            rationale="A bounded plan.", status="draft", confidence=0.8, approval_required=True,
            steps=[PlanStepRecord(
                step_id=str(uuid4()), ordinal=0, action="OBSERVE",
                description="Inspect the simulated scene.", parameters={}, status="pending",
                requires_approval=True,
            )],
        )
        db.add_all([owner, life, plan])
        db.commit()
        token, expires_at, session_id = create_access_token(owner.user_id)
        db.add(UserSessionRecord(session_id=session_id, user_id=owner.user_id, expires_at=expires_at, revoked=False))
        db.commit()

    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    entity_id, plan_id = life.entity_id, plan.plan_id
    denied = client.post(f"/api/v1/life/{entity_id}/plans/{plan_id}/review", json={"decision": "approved"})
    assert denied.status_code == 403

    approved = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/review",
        json={"decision": "approved", "note": "I reviewed the complete plan."},
    )
    assert approved.status_code == 200
    assert approved.json()["plan_status"] == "approved"
    assert approved.json()["approval_required"] is False
    assert approved.json()["execution_started"] is False
    assert approved.json()["side_effects_performed"] is False

    duplicate = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/review", json={"decision": "rejected"}
    )
    assert duplicate.status_code == 409

    with SessionLocal() as db:
        stored = db.get(PlanRecord, plan_id)
        assert stored.status == "approved"
        assert stored.approval_required is False
        assert stored.steps[0].requires_approval is False
        assert db.query(PlanReviewRecord).filter_by(plan_id=plan_id).count() == 1
        life_state = db.get(LifeRecord, entity_id)
        assert life_state.execution_id is None
        assert life_state.execution_status == "idle"


def test_plan_rejection_cancels_plan_and_skips_steps():
    with SessionLocal() as db:
        owner = UserRecord(user_id=str(uuid4()), username=f"plan-reject-{uuid4()}", password_hash="test-only", is_active=True)
        life = LifeRecord(entity_id=str(uuid4()), owner_user_id=owner.user_id)
        plan = PlanRecord(
            plan_id=str(uuid4()), entity_id=life.entity_id, title="Rejected plan",
            rationale="Requires owner decision.", status="draft", confidence=0.5, approval_required=True,
            steps=[PlanStepRecord(
                step_id=str(uuid4()), ordinal=0, action="WALK", description="Move in simulation.",
                parameters={}, status="pending", requires_approval=True,
            )],
        )
        db.add_all([owner, life, plan])
        db.commit()
        token, expires_at, session_id = create_access_token(owner.user_id)
        db.add(UserSessionRecord(session_id=session_id, user_id=owner.user_id, expires_at=expires_at, revoked=False))
        db.commit()

    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    response = owner_client.post(
        f"/api/v1/life/{life.entity_id}/plans/{plan.plan_id}/review",
        json={"decision": "rejected", "note": "Do not run this plan."},
    )
    assert response.status_code == 200
    assert response.json()["plan_status"] == "cancelled"
    assert response.json()["approval_required"] is False
    assert response.json()["execution_started"] is False
    with SessionLocal() as db:
        stored = db.get(PlanRecord, plan.plan_id)
        assert stored.status == "cancelled"
        assert stored.approval_required is False
        assert stored.steps[0].status == "skipped"
        assert db.query(PlanReviewRecord).filter_by(plan_id=plan.plan_id).one().decision == "rejected"



def _create_reviewed_plan_for_preflight(actions):
    with SessionLocal() as db:
        owner = UserRecord(
            user_id=str(uuid4()),
            username=f"preflight-owner-{uuid4()}",
            password_hash="test-only",
            is_active=True,
        )
        life = LifeRecord(entity_id=str(uuid4()), owner_user_id=owner.user_id)
        plan_id = str(uuid4())
        plan = PlanRecord(
            plan_id=plan_id,
            entity_id=life.entity_id,
            title="Preflight test plan",
            rationale="A plan used to validate executor readiness.",
            status="approved",
            confidence=0.9,
            approval_required=False,
            steps=[
                PlanStepRecord(
                    step_id=str(uuid4()),
                    ordinal=index,
                    action=action,
                    description=f"Test action {action}",
                    parameters={},
                    status="pending",
                    requires_approval=False,
                )
                for index, action in enumerate(actions)
            ],
        )
        db.add_all([owner, life, plan])
        db.flush()
        db.add(PlanReviewRecord(
            review_id=str(uuid4()),
            plan_id=plan_id,
            entity_id=life.entity_id,
            reviewer_id=owner.user_id,
            decision="approved",
            note="Owner approved for preflight.",
        ))
        db.commit()
        token, expires_at, session_id = create_access_token(owner.user_id)
        db.add(UserSessionRecord(
            session_id=session_id,
            user_id=owner.user_id,
            expires_at=expires_at,
            revoked=False,
        ))
        db.commit()
        return life.entity_id, plan_id, owner.user_id, token


def test_plan_execution_preflight_blocks_actions_not_supported_by_mhr():
    entity_id, plan_id, _, token = _create_reviewed_plan_for_preflight(["WALK", "OBSERVE"])
    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})

    denied = client.get(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/execution-preflight"
    )
    assert denied.status_code == 403

    response = owner_client.get(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/execution-preflight"
    )
    assert response.status_code == 200
    result = response.json()
    assert result["ready"] is False
    assert result["execution_started"] is False
    assert result["side_effects_performed"] is False
    assert result["autonomy_enabled"] is False
    assert result["steps"][0]["ready"] is True
    assert result["steps"][1]["ready"] is False
    assert "step_1:action_not_supported_by_mhr_runtime" in result["blockers"]

    with SessionLocal() as db:
        life = db.get(LifeRecord, entity_id)
        plan = db.get(PlanRecord, plan_id)
        assert life.execution_id is None
        assert life.execution_status == "idle"
        assert plan.status == "approved"


def test_plan_execution_preflight_marks_supported_simulated_plan_ready_without_dispatch():
    entity_id, plan_id, _, token = _create_reviewed_plan_for_preflight(["WALK", "WAVE"])
    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})

    response = owner_client.get(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/execution-preflight"
    )
    assert response.status_code == 200
    result = response.json()
    assert result["ready"] is True
    assert result["executor_contract"] == "simulated_mhr_actions_v1"
    assert all(step["ready"] for step in result["steps"])
    assert result["execution_started"] is False
    assert result["side_effects_performed"] is False

    with SessionLocal() as db:
        life = db.get(LifeRecord, entity_id)
        assert life.execution_id is None
        assert life.execution_status == "idle"



def test_plan_execution_preflight_blocks_unimplemented_action_parameters():
    entity_id, plan_id, _, token = _create_reviewed_plan_for_preflight(["WALK"])
    with SessionLocal() as db:
        plan = db.get(PlanRecord, plan_id)
        plan.steps[0].parameters = {"speed": 0.7}
        db.commit()

    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    response = owner_client.get(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/execution-preflight"
    )
    assert response.status_code == 200
    result = response.json()
    assert result["ready"] is False
    assert "step_0:action_parameters_not_supported_by_current_runtime" in result["blockers"]
    assert result["execution_started"] is False



def test_plan_execution_requires_owner_and_advances_one_step_at_a_time():
    entity_id, plan_id, _, token = _create_reviewed_plan_for_preflight(["WALK", "WAVE"])
    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})

    denied = client.post(f"/api/v1/life/{entity_id}/plans/{plan_id}/execute")
    assert denied.status_code == 403

    started = owner_client.post(f"/api/v1/life/{entity_id}/plans/{plan_id}/execute")
    assert started.status_code == 200
    first = started.json()
    assert first["status"] == "running"
    unauthenticated_result = client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/executions/{first['execution_id']}/step-result",
        json={"status": "completed", "revision": 1},
    )
    assert unauthenticated_result.status_code == 403
    assert first["revision"] == 1
    assert first["current_step"]["action"] == "WALK"
    assert first["execution_started"] is True
    assert first["side_effects_performed"] is False
    assert first["autonomy_enabled"] is False
    assert first["result_trust"] == "client_reported_not_independently_verified"

    duplicate = owner_client.post(f"/api/v1/life/{entity_id}/plans/{plan_id}/execute")
    assert duplicate.status_code == 409

    premature = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/executions/{first['execution_id']}/step-result",
        json={"status": "completed", "revision": 2},
    )
    assert premature.status_code == 409

    first_result = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/executions/{first['execution_id']}/step-result",
        json={"status": "completed", "revision": 1, "detail": "MHR client reports WALK completed."},
    )
    assert first_result.status_code == 200
    second = first_result.json()
    assert second["status"] == "running"
    assert second["revision"] == 2
    assert second["next_step"]["action"] == "WAVE"

    second_result = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/executions/{first['execution_id']}/step-result",
        json={"status": "completed", "revision": 2, "detail": "MHR client reports WAVE completed."},
    )
    assert second_result.status_code == 200
    final = second_result.json()
    assert final["status"] == "completed"
    assert final["next_step"] is None

    with SessionLocal() as db:
        plan = db.get(PlanRecord, plan_id)
        execution = db.query(PlanExecutionRecord).filter_by(plan_id=plan_id).one()
        life = db.get(LifeRecord, entity_id)
        assert plan.status == "completed"
        assert [step.status for step in plan.steps] == ["completed", "completed"]
        assert plan.steps[0].result_detail == "MHR client reports WALK completed."
        assert plan.steps[1].result_detail == "MHR client reports WAVE completed."
        assert execution.status == "completed"
        assert execution.current_step_id is None
        assert life.execution_status == "completed"
        memory = db.query(MemoryRecord).filter_by(entity_id=entity_id, source="plan_execution").one()
        assert memory.context["result_trust"] == "client_reported_not_independently_verified"

    listed = owner_client.get(f"/api/v1/life/{entity_id}/plans")
    assert listed.status_code == 200
    listed_plan = next(item for item in listed.json() if item["plan_id"] == plan_id)
    assert listed_plan["steps"][0]["result_detail"] == "MHR client reports WALK completed."


def test_plan_execution_failure_skips_remaining_steps_and_is_terminal():
    entity_id, plan_id, _, token = _create_reviewed_plan_for_preflight(["WALK", "WAVE"])
    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    started = owner_client.post(f"/api/v1/life/{entity_id}/plans/{plan_id}/execute")
    assert started.status_code == 200
    execution_id = started.json()["execution_id"]

    failed = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/executions/{execution_id}/step-result",
        json={"status": "failed", "revision": 1, "detail": "MHR runtime reported a motion error."},
    )
    assert failed.status_code == 200
    assert failed.json()["status"] == "failed"

    replay = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/executions/{execution_id}/step-result",
        json={"status": "completed", "revision": 1},
    )
    assert replay.status_code == 409

    with SessionLocal() as db:
        plan = db.get(PlanRecord, plan_id)
        execution = db.query(PlanExecutionRecord).filter_by(plan_id=plan_id).one()
        assert plan.status == "failed"
        assert [step.status for step in plan.steps] == ["failed", "skipped"]
        assert execution.status == "failed"


def test_admin_token_cannot_control_or_report_actions_for_owner_bound_life():
    entity_id, _, _, _ = _create_reviewed_plan_for_preflight(["WALK"])
    command = client.post(
        f"/api/v1/life/{entity_id}/commands",
        json={"action": "WAVE", "request_id": "admin-should-not-control", "parameters": {}},
    )
    assert command.status_code == 403



def test_plan_execution_pause_resume_and_emergency_stop_are_owner_controlled():
    entity_id, plan_id, _, token = _create_reviewed_plan_for_preflight(["WALK", "WAVE"])
    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    started = owner_client.post(f"/api/v1/life/{entity_id}/plans/{plan_id}/execute")
    assert started.status_code == 200
    execution_id = started.json()["execution_id"]
    active_reset = owner_client.post(f"/api/v1/life/{entity_id}/reset")
    assert active_reset.status_code == 409

    paused = owner_client.post(
        f"/api/v1/life/{entity_id}/commands",
        json={"action": "PAUSE", "parameters": {}},
    )
    assert paused.status_code == 200
    assert paused.json()["execution_status"] == "paused"

    blocked_result = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/executions/{execution_id}/step-result",
        json={"status": "completed", "revision": 1},
    )
    assert blocked_result.status_code == 409

    resumed = owner_client.post(
        f"/api/v1/life/{entity_id}/commands",
        json={"action": "RESUME", "parameters": {}},
    )
    assert resumed.status_code == 200
    assert resumed.json()["execution_status"] == "running"

    stopped = owner_client.post(
        f"/api/v1/life/{entity_id}/commands",
        json={"action": "STOP", "parameters": {}},
    )
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "STOPPED"
    assert stopped.json()["execution_status"] == "cancelled"

    with SessionLocal() as db:
        plan = db.get(PlanRecord, plan_id)
        execution = db.query(PlanExecutionRecord).filter_by(plan_id=plan_id).one()
        assert plan.status == "cancelled"
        assert [step.status for step in plan.steps] == ["cancelled", "skipped"]
        assert execution.status == "cancelled"
        assert execution.current_step_id is None

    late_result = owner_client.post(
        f"/api/v1/life/{entity_id}/plans/{plan_id}/executions/{execution_id}/step-result",
        json={"status": "completed", "revision": 1},
    )
    assert late_result.status_code == 409


def test_plan_execution_cannot_be_updated_through_generic_execution_endpoint():
    entity_id, plan_id, _, token = _create_reviewed_plan_for_preflight(["WALK"])
    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    started = owner_client.post(f"/api/v1/life/{entity_id}/plans/{plan_id}/execute")
    execution_id = started.json()["execution_id"]

    response = owner_client.post(
        f"/api/v1/life/{entity_id}/executions/{execution_id}",
        json={"status": "completed", "revision": 1},
    )
    assert response.status_code == 409



def test_owner_bound_actions_reject_unknown_parameters_and_admin_controls():
    entity_id, _, _, token = _create_reviewed_plan_for_preflight(["WALK"])
    owner_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})

    invalid_parameters = owner_client.post(
        f"/api/v1/life/{entity_id}/commands",
        json={"action": "WALK", "parameters": {"speed": 0.5}},
    )
    assert invalid_parameters.status_code == 422

    admin_reset = client.post(f"/api/v1/life/{entity_id}/reset")
    assert admin_reset.status_code == 403
    admin_autonomy = client.post(f"/api/v1/life/{entity_id}/autonomy", params={"enabled": "false"})
    assert admin_autonomy.status_code == 403

    owner_reset = owner_client.post(f"/api/v1/life/{entity_id}/reset")
    assert owner_reset.status_code == 200


def test_verified_simulation_event_flows_into_next_cognition_context(monkeypatch):
    """环境事件经持久化观察与反馈处理后，应进入下一轮认知快照。"""
    import json
    from app.ai.contracts import ModelResponse
    from app.ai.router import ModelRouter
    from app.ai.simulation_world import create_simulation, record_observation, record_simulation_event

    class Provider:
        name = "simulation-cognition-closure-test"

        async def complete(self, request):
            role = request.model.removesuffix("-test")
            return ModelResponse(
                provider=self.name,
                model=request.model,
                content=json.dumps({
                    "role": role,
                    "summary": f"{role} reviewed persisted simulation evidence.",
                    "findings": [],
                    "relevant_goal_ids": [],
                    "plan_steps": (
                        [{"action": "OBSERVE", "description": "Inspect the next scene state.", "parameters": {}}]
                        if role == "planner" else []
                    ),
                    "confidence": 0.8,
                    "requires_human_review": True,
                    "side_effects_allowed": False,
                }),
                request_id=f"closure-{role}",
                finish_reason="stop",
                usage={},
            )

    roles = ("perception", "memory", "planner", "safety", "reflection")
    monkeypatch.setenv(
        "AI_AGENT_MODELS_JSON",
        json.dumps({role: f"{role}-test" for role in roles}),
    )
    router = ModelRouter(
        providers={"test": Provider()},
        task_routes={role: "test" for role in roles},
    )
    monkeypatch.setattr("app.main.build_router_from_environment", lambda: router)

    entity_id = create_life()
    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="cognition-feedback-room",
            seed=23, world_state={"gravity": 9.81, "time_scale": 1.0},
        )
        simulation_id = simulation["simulation_id"]
        observation = record_observation(
            db, entity_id=entity_id, simulation_id=simulation_id,
            observation_type="visual",
            payload={"hazard": "none", "landmark": "blue-door"},
        )
        event = record_simulation_event(
            db, entity_id=entity_id, simulation_id=simulation_id,
            external_event_id="cognition-feedback-001",
            event_type="exploration_completed",
            observation_ids=[observation["observation_id"]],
            payload={"result": "landmark recorded"},
        )
    assert event["status"] == "processed"

    response = client.post(
        f"/api/v1/life/{entity_id}/cognition/cycles",
        json={
            "objective": "Use the latest verified simulated exploration feedback",
            "observations": {},
            "outcome": {"status": "observed", "source": "simulation"},
        },
    )
    assert response.status_code == 200
    snapshot = response.json()["context_snapshot"]
    assert snapshot["simulation_world"]["simulation_id"] == simulation_id
    assert snapshot["simulation_world"]["recent_observations"][0]["observation_id"] == observation["observation_id"]
    assert snapshot["simulation_world"]["recent_events"][0]["event_id"] == event["event_id"]
    assert snapshot["simulation_world"]["recent_events"][0]["feedback_id"] == event["feedback_id"]
    assert snapshot["recent_simulated_experiences"][0]["feedback_id"] == event["feedback_id"]
    assert snapshot["recent_simulated_experiences"][0]["event_type"] == "exploration_completed"
    assert response.json()["side_effects_performed"] is False
