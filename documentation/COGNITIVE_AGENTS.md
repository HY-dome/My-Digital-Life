# Cognitive agent contracts and coordinator

## Implemented roles

The internal agent layer defines five bounded roles:

- perception: interpret supplied simulated observations and uncertainty
- memory: identify relevant supplied memory without inventing history
- planner: draft ordered proposals only
- safety: review hazards, uncertainty, and constraints
- reflection: evaluate supplied outcomes and distinguish evidence from speculation

Each task carries a life-entity ID, objective, and explicitly supplied context. Each response must validate as a typed proposal with summary, findings, referenced goal IDs, optional draft steps, confidence, and mandatory safety fields.

## Proposal-only boundary

Every accepted proposal has:

- `requires_human_review = true`
- `side_effects_allowed = false`

The schema rejects attempts to grant side-effect permission. The runner rejects malformed JSON, invalid fields, and role mismatches. A sequence can contain at most five distinct roles; each later role receives prior proposals as context.

The coordinator does not write to the database, approve plans, call body controls, or execute proposed steps. Agent output is untrusted model output and must be validated by downstream deterministic services before it can be stored or shown as an approved plan.

## Model routing

Each role is passed to the provider-neutral `ModelRouter` using the role name as the task key. Model names are configured per role by the internal caller. Provider credentials remain server-side environment configuration. No public API endpoint exposes agent runs at this milestone.

## Context assembly

A read-only context builder now assembles one entity-scoped snapshot for agent tasks. It includes life safety/runtime status, current motivational drives, proposed/active goals, and relevant non-archived, non-expired memories. Memory selection uses a bounded lexical-overlap + importance + confidence score; English tokens and Chinese character bigrams are supported. The builder reads at most 100 recent eligible memories and returns a bounded top set with provenance metadata. It does not update recall counters or mutate stored state. This is a deterministic lexical baseline, not semantic/vector retrieval.

## Remaining work

- Persist agent run metadata, input/output provenance, latency, token usage, and failure state.
- Add authenticated, permission-checked API entry points.
- Add vector/semantic memory retrieval, richer time-aware relevance, and evidence-linked goal-ranking context builders.
- Add independent safety review over plan steps.
- Add user approval and sandbox execution only after the STOP/PAUSE interlock is proven end-to-end.
- Evaluate model quality and prompt-injection resistance with adversarial fixtures.
