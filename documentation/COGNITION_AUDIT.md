# Cognition and Plan Audit Records

## Data model

- `agent_cycles` records one bounded cognitive pass, its entity, objective, context snapshot, supplied observations/outcome, lifecycle status, timestamps, and failure summary.
- `agent_proposals` records each completed role in pipeline order, provider/model, provider request ID, elapsed milliseconds, usage metadata, strict proposal JSON, and current review summary.
- `agent_proposal_reviews` records one owner decision for a completed proposal. A unique proposal constraint permits one final decision per proposal.
- `plans` and `plan_steps` store ordered, non-executable draft plans. Cognition-derived plans retain their source planner proposal ID.
- `plan_reviews` records one owner decision for a plan, including reviewer subject, approved/rejected decision, note, and timestamp. A unique plan constraint permits one final decision per plan.

## Proposal review boundary

`POST /api/v1/life/{entity_id}/cognition/proposals/{proposal_id}/review` accepts a final `approved` or `rejected` decision. It requires an authenticated account that owns the life entity, scopes the proposal lookup by proposal and entity, accepts only completed proposals, and allows only one final decision.

Reviewing a planner proposal does not create a plan or execute it. A cognition-derived plan can be created only after both the planner proposal and the safety proposal from the same cycle have been approved by the owner.

## Plan review boundary

`POST /api/v1/life/{entity_id}/plans/{plan_id}/review` accepts one owner decision for an unreviewed draft plan.

- The request must use an authenticated account that owns the life entity. The bootstrap/admin API token is not sufficient to approve a plan.
- Approval changes the plan status to `approved`, clears the plan-level approval flag, and clears the step approval flags. It does not start an execution, enable autonomy, dispatch a body command, or perform external side effects.
- Rejection changes the plan status to `cancelled` and marks its pending steps `skipped`.
- A plan can receive only one final decision. Review events are stored separately in `plan_reviews`; there is no edit/delete API.
- The endpoint returns `execution_started: false` and `side_effects_performed: false` to make the boundary explicit.

Plan approval is a prerequisite for a future execution workflow, not an execution API. A separate executor still needs to revalidate action names and parameters, check current safety state and stop state, require explicit execution authorization, dispatch bounded actions, and record each result before the cognition/reflection loop can claim completion.

## Execution preflight boundary

The endpoint \`GET /api/v1/life/{entity_id}/plans/{plan_id}/execution-preflight\` is an owner-only, read-only readiness check. It does not dispatch actions or change the plan.

The current simulated MHR executor contract supports only \`IDLE\`, \`WALK\`, \`TURN\`, \`SIT\`, \`STAND\`, \`WAVE\`, and \`LOOK\`, with empty parameter objects. Cognitive/planning actions such as \`OBSERVE\`, \`WAIT\`, \`THINK\`, \`SPEAK\`, and \`ASK_USER\` are not body-runtime actions and are reported as blockers. A plan is marked ready only when its owner approval audit is present, the plan and all steps remain in the expected approved/pending state, the life is not paused or stopped, no execution is active, autonomy remains disabled, and every step matches the current MHR action contract.

A ready preflight is not an execution authorization and does not guarantee a later dispatch will succeed. The future executor must repeat all checks under a transaction/lock at start time and before each step, bind every dispatched action to its plan/step IDs, and stop on any failed, cancelled, stale, or unsafe result.

## Storage and migration

Review records are append-only through the application workflow. This is not cryptographic or DBA-proof immutability; database administrators can still alter stored data. Database-level tamper evidence remains future hardening work.

- Migration `0006_agent_review` creates proposal review events.
- Migration `0024_plan_reviews` creates owner plan review events and their unique constraint/entity-time index.

## Existing audit behavior

Completed proposals are committed after each role. If a later role fails, earlier proposals remain available and the cycle is marked `failed` with a redacted error category and failed-role marker. Raw provider exception text is not stored. `read_cycle_audit` requires both cycle ID and owning entity ID and returns review events for that cycle.

## Data minimization and limits

Observations and outcomes are bounded to 8,000 serialized characters each; objectives are bounded to 2,000 characters. Context snapshots are stored because they are necessary to explain what information informed a proposal. Do not place credentials, secrets, or unnecessary personal data in observations.


## Sequential plan execution boundary

- POST /api/v1/life/{entity_id}/plans/{plan_id}/execute is an explicit owner-only start operation. It requires the one-time owner approval record and revalidates the approved plan, every pending step, empty action parameters, supported MHR action names, life state, active execution state, and disabled autonomy while holding the life/plan row locks.
- POST /api/v1/life/{entity_id}/plans/{plan_id}/executions/{execution_id}/step-result accepts one owner-authenticated client result with the expected execution revision. Only after a step is reported completed does the server make the next single step current. Failed or cancelled steps terminate the plan and mark remaining pending steps skipped. Stale/out-of-order revisions and terminal replay are rejected.
- A plan receives at most one execution record. The first step becomes running; the response contains exactly one current step. The endpoint creates an orchestration record and audit event, but does not itself dispatch a physical action or claim an external side effect.
- PAUSE, RESUME, and STOP remain owner-controlled for owner-bound lives. Emergency stop cancels the active plan execution, marks the current step cancelled, skips later steps, and prevents late results from reopening it. Plan executions cannot be completed through the older generic execution-update endpoint.
- The web/MHR client result is explicitly recorded as client_reported_not_independently_verified. It is evidence supplied by the runtime client, not proof that a real-world movement occurred. A hardware actuator integration, trusted runtime attestation, and physical safety validation are not implemented.
- The bootstrap/admin token cannot issue commands or report execution results for an owner-bound life. Legacy admin-created unowned simulation entities retain their existing admin-operated development workflow; plan execution itself always requires an authenticated owning account.

The current executor is therefore a manually started, sequential simulation orchestration layer. It is not autonomous execution and does not yet establish a verified action-to-body feedback loop.


Additional control hardening: on owner-bound entities, the legacy command, execution-result, autonomy, and reset routes now require the owning account; the bootstrap/admin bearer cannot operate another user's life. Current MHR commands reject non-empty parameters rather than silently accepting unsupported movement controls. Reset is blocked while a plan execution is active; the owner must pause/resume or emergency-stop it first. Emergency stop records the active step as cancelled, which is represented by migration 0026.


Each plan step now retains its own result_detail alongside its terminal status and revision. This preserves intermediate-step reports even when the executor advances to the next step. The value remains explicitly client-reported evidence, not independently verified physical truth; the plan read model exposes it for audit.


- Migration 0025 creates the one-time plan execution orchestration record.
- Migration 0026 permits an active plan step to be marked cancelled during emergency stop.
- Migration 0027 adds nullable per-step result detail so intermediate client reports are retained after the executor advances.
- The web control center now lists approved plans, runs the read-only preflight, and requires a deliberate owner click to start. It sends exactly one action request to the MHR viewport at a time and submits a result before requesting the next step. Logging out during a plan first requests emergency stop.
