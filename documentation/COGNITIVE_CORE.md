# Cognitive core: goals and draft plans

## Scope

The cognitive core currently stores explicit goals and structured plans. It is a durable data foundation for later planning agents, not a completed reasoning system. No model is currently generating goals, selecting priorities, or reasoning autonomously.

## Goals

A goal belongs to one life entity and stores:

- title and description
- category: user-directed, survival, exploration, social, learning, or maintenance
- priority and progress, each constrained to [0, 1]
- status: proposed, active, paused, completed, or abandoned
- source, optional timezone-aware due date, and structured context

Allowed status transitions are:

- proposed → active, paused, completed, abandoned
- active → paused, completed, abandoned
- paused → active, completed, abandoned
- completed and abandoned are terminal

Completing a goal sets progress to 1.0. The API rejects invalid transitions and null updates to required values.

## Plans

A plan is stored as a draft linked to its life entity and optionally to one of that entity's goals. It contains a rationale, confidence score, and ordered steps.

Each step stores an allowlisted planning action, description, JSON parameters, pending status, and an approval-required flag. The server forces both plan-level and step-level approval requirements to true.

**Plans are not executable yet.** There is no plan approval endpoint, scheduler, action runner, or path from a draft plan directly to body movement. This prevents a stored plan from being mistaken for an authorized action. A future execution layer must include identity/authentication, explicit user approval, safety checks, and a verified STOP/PAUSE interlock.

## API

- `POST /api/v1/life/{entity_id}/goals` — create a proposed goal.
- `GET /api/v1/life/{entity_id}/goals` — list goals, optionally filtered by status.
- `PATCH /api/v1/life/{entity_id}/goals/{goal_id}` — update goal metadata, progress, or legal status.
- `POST /api/v1/life/{entity_id}/plans` — create an approval-gated draft plan with ordered steps.
- `GET /api/v1/life/{entity_id}/plans` — list plans, optionally filtered by status.

The current planning action allowlist includes the prototype body actions plus THINK, RECALL_MEMORY, OBSERVE, ASK_USER, WAIT, and SPEAK. These are labels in a draft plan, not executable tool calls.

## Database

Alembic migration `0003_goals_plans` creates `goals`, `plans`, and `plan_steps`. Constraints enforce status values, priority/progress/confidence ranges, and unique step order within each plan.

## Motivational drives

The API also stores a bounded drive profile per life entity: energy need, social need, safety need, comfort need, curiosity drive, and competence drive. Each value is normalized to [0, 1]. Updates require a reason/source and append an auditable revision event. These values are abstract simulation variables, not biological measurements. No automatic drive dynamics or goal-priority engine exists yet. See [Motivational Drives](MOTIVATION_DRIVES.md).

## Next cognitive milestones

1. Add explicit simulated motivation/drive state with provenance and bounded update rules.
2. Add a deterministic goal-priority evaluator and explainable scoring.
3. Connect memory retrieval to plan drafting with source-memory references.
4. Add a model-provider-neutral reasoning interface and multi-agent role contracts.
5. Add human approval UI and authenticated plan approval.
6. Add a sandbox-only plan executor after the safety interlock and test environment are verified.


## Drive-aware goal ranking

The API now provides `GET /api/v1/life/{entity_id}/goals/recommendations`. It ranks proposed and active goals using a deterministic, explainable heuristic:

`score = 0.35 × user_priority + 0.65 × category_drive_alignment`

Category alignment is a weighted average of the relevant bounded drive values:

- survival: 45% safety need, 35% energy need, 20% comfort need
- social: 80% social need, 20% comfort need
- exploration: 75% curiosity, 25% competence
- learning: 65% curiosity, 35% competence
- maintenance: 60% energy need, 40% comfort need
- user-directed: 60% competence, 40% curiosity

The response includes the score, component values, drive revision, and a short rationale. Paused, completed, and abandoned goals are excluded. Ties are resolved deterministically.

This is a transparent baseline policy, not an AI-generated judgment, an emotional model, or a claim of human-like motivation. The weights are provisional and must be evaluated against simulated scenarios before they can drive autonomous behavior. Ranking alone never executes a plan or action.
