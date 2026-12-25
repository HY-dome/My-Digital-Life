# Motivational drive state

## Purpose

The drive layer provides bounded, inspectable motivation variables that a future cognition system can use when ranking goals. These are abstract simulation signals, not biological measurements, medical values, or proof of consciousness.

## Drive meanings

Every value is normalized to [0, 1]:

- energy_need: urgency for rest or recovery; higher means more unmet need.
- social_need: urgency for social interaction; higher means stronger unmet need.
- safety_need: urgency associated with perceived danger or uncertainty; higher means stronger caution demand.
- comfort_need: unmet environmental comfort; higher means stronger comfort demand.
- curiosity_drive: approach motivation for exploration and learning; higher means stronger curiosity.
- competence_drive: approach motivation for challenge and mastery; higher means stronger competence-seeking.

Initial defaults are deliberately neutral/low-risk: energy 0.2, social 0.2, safety 0.1, comfort 0.15, curiosity 0.5, and competence 0.4.

## Update model

The API does not currently simulate body metabolism, emotion, fatigue, or social interaction. Drive values change only when an authorized caller submits a bounded update with a reason and source (user, simulation, agent, or system). Every update increments a revision and appends a drive event containing the changed fields and complete resulting snapshot.

This makes changes auditable and gives future simulation systems provenance. There is no automatic decay or hidden background update loop yet.

## API

- GET /api/v1/life/{entity_id}/drives — read the current profile; creates the default profile on first access.
- PATCH /api/v1/life/{entity_id}/drives — update one or more drive values with a required reason and source.
- GET /api/v1/life/{entity_id}/drives/events — inspect the append-only update history.

## Database

Alembic migration 0004_drive_state creates drive_states and drive_events. Database constraints enforce the [0, 1] range and unique per-entity event revisions.

## Goal-ranking integration

The current deterministic goal recommender uses these bounded variables to rank proposed and active goals by category. The scoring formula and category weights are documented in [Cognitive Core](COGNITIVE_CORE.md). Ranking is advisory only: it does not approve plans or execute actions.

## Next steps

1. Define validated simulation events that influence each drive.
2. Add decay/recovery dynamics with bounded rates and deterministic replay.
3. Evaluate and calibrate the initial explainable goal-scoring weights against simulated scenarios.
4. Evaluate whether drive updates produce coherent, non-oscillating goal priorities.
5. Only then connect these signals to model-based planning agents.
