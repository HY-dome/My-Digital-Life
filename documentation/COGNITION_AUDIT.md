# Cognition Audit Records

## Data model

- `agent_cycles` records one bounded cognitive pass, its entity, objective, context snapshot, supplied observations/outcome, lifecycle status, timestamps, and failure summary.
- `agent_proposals` records each completed role in pipeline order, provider/model, provider request ID, elapsed milliseconds, usage metadata, strict proposal JSON, and current review summary.
- `agent_proposal_reviews` records the human decision as a separate event: proposal, entity, reviewer subject, approved/rejected decision, note, and timestamp. A unique proposal constraint permits one final decision per proposal.
- Each successfully generated proposal starts in `pending` review. Failed role rows use `not_applicable` because no proposal exists to review.

## Review boundary

`review_proposal` is an internal service function, not an HTTP endpoint. It requires a principal carrying the `agent_proposals:review` permission, scopes the proposal lookup by both proposal and entity, accepts only completed proposals, and allows only one final decision. The principal must come from a trusted authentication/authorization layer; this repository does not yet provide that layer, so callers must not construct principals from untrusted request fields.

The review event is append-only by application workflow: the service inserts a decision event and updates the proposal's denormalized current-status fields in one transaction. The service offers no edit/delete operation. This is not cryptographic or DBA-proof immutability; database administrators can still alter stored data. Database-level tamper evidence and authenticated identity integration remain future hardening work.

## Execution boundary

Approval is not execution. It does not create a plan, enable autonomy, call a body controller, write memories/goals/drives, or perform external side effects. Rejected proposals remain recorded. No review HTTP route is exposed until authentication and per-entity authorization are implemented.

## Existing audit behavior

Completed proposals are committed after each role. If a later role fails, earlier proposals remain available and the cycle is marked `failed` with a redacted error category and failed-role marker. Raw provider exception text is not stored. `read_cycle_audit` requires both cycle ID and owning entity ID and returns review events for that cycle.

## Data minimization and limits

Observations and outcomes are bounded to 8,000 serialized characters each; objectives are bounded to 2,000 characters. Context snapshots are stored because they are necessary to explain what information informed a proposal. Do not place credentials, secrets, or unnecessary personal data in observations.

## Migration

Migration `0006_agent_review` follows `0005_agent_audit` and creates the review-event table, unique constraint, and entity/time index.
