# Integrated Cognitive Pipeline

## Purpose

CognitionService connects the entity-scoped database context builder to provider-neutral, proposal-only cognitive agents. It is an internal application service, not a public HTTP endpoint. It does not grant an agent direct execution authority.

## Cycle

1. Build a read-only snapshot for exactly one entity: life status and autonomy gate, motivational signals, goals, memories, recent simulation evidence and bounded body/world context.
2. Pass bounded, JSON-serializable simulated observations to the perception role.
3. Pass supplied context and prior proposals through memory and planner roles.
4. Run safety review after the earlier proposal roles so it can inspect their outputs.
5. Run reflection only when a concrete outcome object is supplied; it must not invent an outcome.

Every role returns a strict typed proposal. The normal cognition cycle does not directly execute body actions, approve plans, or treat unreviewed proposals as facts.

## Persistence and audit

Cognition cycles and agent proposal runs are persisted through the database records and migration-backed schema. The audit captures cycle status, bounded context snapshot, role/order, provider and model metadata when available, request ID, duration, usage, proposal payload, review status, and redacted failure information. The entity-scoped audit reader restricts results to the owning life entity.

Proposal review records are persisted separately. The current review and execution services are internal application services; a complete public HTTP review workflow, reviewer-role administration, and database-level tamper-evident audit chain are not yet available.

## Memory retrieval

The retrieval layer supports bounded lexical fallback and optional hybrid ranking when embeddings have been explicitly supplied. OpenAI-compatible and mock embedding providers implement a provider-neutral contract. Indexing is explicit rather than automatically invoked by the normal cognition cycle. External embedding services receive memory text only when the caller explicitly opts into that provider.

The current vector representation is bounded JSON data. It is not a pgvector-backed large-scale index. Lexical retrieval remains the default.

## Invocation and security boundary

The service accepts a SQLAlchemy session, entity ID, objective, optional simulated observations, and optional outcome. Model selection is explicit through the configured model-by-role mapping and ModelRouter.

AI output is untrusted. It must not bypass deterministic validation, ownership checks, autonomy gates, proposal review, or execution safety controls. No unauthenticated public cognition endpoint or real-world actuator is exposed.

## Current limitations

- Agent roles produce proposals; they do not autonomously execute a continuous life loop.
- Persisted audit history does not by itself prove that every configured external model provider is reachable or correctly configured.
- Memory consolidation produces evidence-linked candidates; promotion remains owner-review gated and conservative.
- Semantic retrieval uses bounded JSON vectors rather than pgvector.
- Public reviewer-role administration and HTTP review endpoints remain future work.
- Automated tests exist, but the latest GitHub Actions runs did not allocate runners and therefore did not execute test steps. Runtime verification remains pending.
- No real-world device control is enabled.

## Next implementation stage

Connect verified simulator outcomes to the next cognition cycle through a bounded integration coordinator. Keep each boundary explicit: observation provenance, context snapshot, proposal generation, independent safety review, human approval where required, sandbox execution, and measured outcome feedback. Add end-to-end tests before enabling any longer-running autonomy.

## Deterministic experience feedback

The internal `apply_simulated_experience` rule engine accepts only allowlisted simulator events and requires a stable event ID plus simulation and observation provenance. Fixed, bounded rules update motivational drives; a verified goal-step event may advance only an active goal by at most 0.25 per event. Every event writes an immutable feedback record and a drive revision event in the same transaction. Replayed event IDs are idempotent; reuse with a different payload is rejected.

The normal LLM cognition cycle does not call this service and cannot supply arbitrary drive deltas. The simulator/integration layer must call it only after validating a completed sandbox event. Recent feedback evidence and before/after state are included in the next cognition context. No public event-ingestion route or real-world actuator is exposed.

