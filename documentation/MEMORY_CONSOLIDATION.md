# Evidence-grounded memory consolidation

## Current contract

The first consolidation stage is intentionally conservative. It scans at most 500 non-archived, non-expired episodic memories belonging to one life entity. A candidate is created only when at least two records have exactly the same normalized content (case and whitespace normalization only).

Each candidate stores:
- the unchanged content of the first supporting episode;
- the exact source memory IDs;
- evidence count and the minimum confidence among supporting records;
- a deterministic SHA-256 fingerprint for idempotency;
- a pending review status.

## Safety boundaries

- No LLM output is accepted as evidence by this service.
- No paraphrase, causal inference, generalization, or unsupported fact synthesis is performed.
- Archived and expired episodes are excluded.
- Records from another entity are excluded.
- Candidate creation does not modify, archive, or promote source memories.
- Candidates are not automatically written into long-term memory. A future review workflow must verify every source reference and explicitly approve promotion.
- Repeated identical text is only a candidate signal; it is not proof that the statement is objectively true.

## Next stages

Add reviewer authorization and append-only candidate decisions, then a promotion service that copies only approved candidates while preserving their source IDs and timestamps. Semantic embedding retrieval remains a separate replaceable adapter; it must not weaken provenance checks.

## Cognition context integration

Pending candidates are supplied to the cognition context as a separate field named `pending_memory_candidates`. They are never merged into `relevant_memories` and carry the explicit marker `pending_review_not_a_fact`. This allows later agents and reviewers to inspect evidence without silently treating an unapproved candidate as established knowledge.
