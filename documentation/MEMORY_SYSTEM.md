# Digital-life memory system

## Scope of this milestone

This milestone establishes a durable memory store and explicit memory lifecycle APIs. It does not claim that the digital human already understands, autonomously forms, consolidates, or reasons over memories. At this stage, memory records are written by a caller (for example, a user, simulator event producer, or future cognitive agent) and retrieved through deterministic filters.

## Memory taxonomy

### Memory kind

- `episodic`: a particular event or experience with optional occurrence time.
- `semantic`: a fact or concept intended to be reusable across situations.
- `procedural`: a skill, rule, or action procedure.
- `autobiographical`: information describing the entity's own history and continuity.

### Memory tier

- `working`: short-lived context currently relevant to a task.
- `short_term`: recent information intended for near-term use.
- `long_term`: information retained across sessions.

All tiers are persisted in the current implementation. If `expires_at` is omitted, `working` records expire after 6 hours, `short_term` records after 30 days, and `long_term` records have no automatic expiry. A caller may provide a custom expiry; expired records are excluded from ordinary retrieval. Completed, failed, and cancelled action executions automatically create a short-term episodic memory with action, outcome, execution ID, and optional detail. This is deterministic event capture, not AI interpretation. Automated tier promotion, decay, forgetting, summarization, and consolidation are not implemented yet.

## Stored fields

Each record includes its owning life entity, kind, tier, text content, importance and confidence scores, source, optional occurrence and expiry timestamps, structured JSON context, archive status, recall count, last-recalled time, and creation time.

The database stores memory text and structured context. It does not yet generate embeddings, use a vector index, or infer semantic similarity. Current text search is a bounded database substring filter, not semantic retrieval.

## API

All routes are scoped to a life entity:

- `POST /api/v1/life/{entity_id}/memories` — create a memory record.
- `GET /api/v1/life/{entity_id}/memories` — list records; optional filters: `memory_type`, `memory_tier`, `query`, `include_archived`, and `limit`.
- `POST /api/v1/life/{entity_id}/memories/{memory_id}/recall` — increment recall count and record the recall time.
- `POST /api/v1/life/{entity_id}/memories/{memory_id}/archive` — archive a record without destroying its history.

Timestamps supplied to the API must include a timezone. The list endpoint excludes archived and expired records by default. Archived records can be included explicitly, but archived records cannot be recalled through the recall endpoint.

## Safety and data integrity

- A memory must belong to an existing life entity.
- Memory type and tier are allowlisted.
- Content length is bounded; importance and confidence are constrained to [0, 1].
- Expiry must be later than occurrence time when both are provided.
- Database foreign keys preserve ownership integrity.
- The memory schema is versioned through Alembic migration `0002_memory_records`.

## Next memory milestones

1. Add a working-memory buffer with explicit capacity and expiration policy.
2. Expand episodic event ingestion from action outcomes to world, perception, and social simulation events.
3. Add semantic memory extraction with provenance and confidence tracking.
4. Add consolidation jobs that summarize recurring episodes without losing source-event links.
5. Add embedding generation and vector retrieval behind a provider-neutral adapter.
6. Add memory conflict resolution, correction history, user review, and export/deletion controls.
7. Connect memory retrieval to a goal/plan/reasoning loop only after retrieval quality and safety are tested.
