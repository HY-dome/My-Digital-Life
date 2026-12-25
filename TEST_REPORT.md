# Test and verification report

Last reviewed: 2026-12-25
Target branch: `develop`
Current verification status: **persistent life, memory, goal/plan, drive, deterministic goal-ranking, AI adapter, proposal-only agent, and context-builder foundations committed; automated execution evidence still pending**

## Latest implementation

The API has moved from a process-local `_lives` dictionary to SQLAlchemy-backed records:

- PostgreSQL is the Docker Compose database; SQLite is the local development/test backend.
- Alembic owns PostgreSQL schema evolution and the API container applies migrations before Uvicorn starts.
- `lives` persists entity identity, lifecycle status, autonomy gate, revision, last action, and active execution metadata.
- `execution_events` records queued/running/paused/completed/failed/cancelled transitions with execution IDs, monotonic revisions, timestamps, and optional detail. Overlapping actions are rejected while an execution is queued, running, or paused.
- `memory_records` stores typed episodic, semantic, procedural, and autobiographical memories with working/short-term/long-term tiers, retention expiry, importance/confidence, structured context, recall counts, and archive status. Terminal action outcomes automatically produce short-term episodic records.
- `goals`, `plans`, and `plan_steps` persist goal status/progress and ordered draft plans. Plan and step approval are forced on; no plan executor exists.
- `drive_states` and `drive_events` persist six bounded motivational variables and an append-only revision history. These are abstract simulation signals; no automatic drive dynamics exists.
- The goal recommender ranks proposed/active goals with a deterministic 35% user-priority + 65% category-weighted drive-alignment score and returns its factors/rationale. It is advisory only and cannot execute plans.\n- The AI adapter package supports mock and OpenAI-compatible providers, explicit per-task routing, named provider instances, and environment-only API secrets. No external model endpoint is exposed before API authentication and usage controls exist.\n- Five typed cognitive roles and a bounded sequential coordinator accept only JSON proposals with mandatory human review and no side effects. A read-only context builder supplies scoped current state, drives, candidate goals, and non-expired/non-archived memories using lexical relevance; vector retrieval and body execution remain unimplemented.
- A unique constraint prevents duplicate event revisions for the same execution.
- Reset clears the active execution pointer but preserves prior execution history.
- API tests now include a fresh-session persistence check, single-active-execution enforcement, memory create/search/recall/archive/expiry/timezone/action-outcome capture cases, goal lifecycle transitions, approval-gated plan creation, bounded drive-state updates with audit history, deterministic drive-aware goal ranking, provider-neutral AI routing/adapter contracts, typed proposal-only agent coordination, and read-only scoped cognition context assembly.
- CI now runs `alembic upgrade head` against SQLite before the API test suite.
- Compose waits for PostgreSQL health before starting the API; the API image runs `alembic upgrade head` before Uvicorn.

## Existing prototype capabilities

- React/Vite browser client and Three.js human viewport.
- MHR parameter controls for 45 identity, 204 pose, and 72 facial-expression coefficients.
- MHR surface inference adapter, skeleton serialization utilities, motion timeline, and reviewed action-binding workflow.
- Global PAUSE / RESUME / STOP / RESET safety gating, abortable inference, and late-response rejection.
- Backend execution IDs, legal execution transitions, monotonic revisions, idempotent event replay, and stale-event rejection.
- Docker Compose services for web, API, PostgreSQL, Redis, and optional MHR runtime.

## Verification boundaries

- No real MHR model assets are bundled; real-asset loading, mesh quality, anatomy, and motion have not been validated.
- Redis is not yet used by the application.
- Typed memory records, goal records, bounded drive profiles, deterministic goal ranking, provider-neutral AI adapters, typed proposal-only agents, and read-only context assembly are implemented but not yet validated by a functioning test runner. Automatic memory formation/consolidation, embeddings/vector retrieval, automatic drive dynamics, model-based reasoning, persistent agent-run audit, integrated multi-agent workflows, plan approval/execution, visual/audio perception, physics, and autonomous life loops are not implemented.
- API user authentication is not implemented. Compose services remain loopback-bound; do not expose them publicly.
- Autonomy remains disabled and activation is explicitly rejected.
- The MHR action registry remains session-scoped.
- WebSocket streaming is not implemented; the web client currently polls.

## CI evidence

The latest inspected completed workflow run is #599 for commit `0c8a63018c3ce2be73bb0ad2666bffb04778e55e`. All five jobs concluded `failure` without executing any steps. The raw Jobs API showed `runner_id: 0`, an empty `runner_name`, and `steps: []` for all five jobs. The same runner-provisioning pattern was observed on runs #564, #562, #558, #549, #534, #522, #507, #496, and #479. No test output was produced, so these results do not establish whether the source code passes or fails. Run #609 is newer but was still queued/in progress at the latest inspection; its API job had also failed before receiving a runner.

The persistence, memory, cognition, AI adapter, agent, and context changes therefore remain unverified by an executing CI runner. The workflow now explicitly validates Alembic migrations before API tests, but that check has not yet produced execution evidence. No independent local test result has been obtained in this session.

## Required checks before release

- [ ] Obtain readable CI logs or run the full suites in a controlled local environment.
- [ ] Verify Alembic upgrade against PostgreSQL 16, not only SQLite.
- [ ] Verify API create/read/command/execution/reset flows across API process restart.
- [ ] Verify concurrent execution updates and stale request handling.
- [ ] Run web unit tests and production build.
- [ ] Run MHR contract and skeleton serialization tests.
- [ ] Run human-asset audit tooling.
- [ ] Build all containers and validate Compose startup/health.
- [ ] Test with legally obtained real MHR assets and perform visual/anatomical review.
- [ ] Reconcile all documentation and release metadata with verified behavior.

A verification record must include the exact commit, command, environment, date, pass/fail result, and relevant output. Never mark a check as passed based only on a workflow conclusion without readable execution evidence.
