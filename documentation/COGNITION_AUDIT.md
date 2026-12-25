# Cognition Audit Records

## Data model

- `agent_cycles` records one bounded cognitive pass, its entity, objective, context snapshot, supplied observations/outcome, lifecycle status, timestamps, and failure summary.
- `agent_proposals` records each completed role in pipeline order, provider/model, provider request ID, elapsed milliseconds, usage metadata, strict proposal JSON, and review state.
- Each successfully generated proposal starts in `pending` review. This is a record of a proposal, not permission to execute it. Failed role rows use `not_applicable` because no proposal exists to review.
- Completed proposals are committed after each role. If a later role fails, earlier proposals remain available and the cycle is marked `failed` with a redacted error category and failed-role marker. Raw provider exception text is not stored.

## Query boundary

`read_cycle_audit` reads one cycle only when both its cycle ID and owning entity ID match. It returns proposal metadata in ordinal order. This is an internal service function, not an HTTP endpoint; API authentication and per-entity authorization must exist before exposing audit records over HTTP.

## Review and execution

Review fields (`review_status`, reviewer, note, timestamp) are reserved for a future authenticated review workflow. No review mutation endpoint is exposed yet. No proposal is automatically converted to a plan, approved, or executed. Body execution remains disabled.

## Data minimization and limits

Observations and outcomes are bounded to 8,000 serialized characters each; objectives are bounded to 2,000 characters. Context snapshots are stored because they are necessary to explain what information informed a proposal. Do not place credentials, secrets, or unnecessary personal data in observations.

## Migration

Migration `0005_agent_audit` follows `0004_drive_state`. It creates both audit tables and indexes, with foreign-key cascade behavior scoped to the owning life entity.