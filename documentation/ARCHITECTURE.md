# Architecture overview

## Runtime boundaries

The first release uses a modular monolith. The API owns lifecycle state and validates commands. The browser owns presentation and rendering. Later services (AI, physics, speech, persistence) connect through versioned contracts rather than directly mutating shared state.

## Command path

1. A user or planner submits a typed command.
2. The API identifies the target life instance.
3. A deterministic validator checks action type and lifecycle state.
4. The executor applies the accepted state transition.
5. The runtime increments the revision and publishes an event (WebSocket integration is pending).
6. The UI refreshes the visible state.

AI output is untrusted input. It must never bypass the validator or invoke an executor directly.

## Lifecycle states

Initial states: CREATED, INITIALIZING, IDLE, RUNNING, THINKING, ACTING, SLEEPING, PAUSED, STOPPED, ERROR.

The current API prototype implements only a subset. The full state machine will be introduced with tests before autonomous planning is enabled.

## Persistence strategy

The prototype stores instances in process memory. A later milestone will add PostgreSQL migrations, event records, snapshot versioning, and pgvector-backed memory retrieval. Redis is reserved for transient coordination and scheduling, not the source of truth.

## Rendering strategy

Three.js renders the local character and scene. CesiumJS may provide a separate Earth-scale view. Both consume the same simulation state through adapters; they should not create independent competing life states.
