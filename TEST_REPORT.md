# Test and verification report

Last reviewed: 2026-12-25
Target branch: `develop`
Current verification status: **database persistence implementation committed; automated execution evidence still pending**

## Latest implementation

The API has moved from a process-local `_lives` dictionary to SQLAlchemy-backed records:

- PostgreSQL is the Docker Compose database; SQLite is the local development/test backend.
- Alembic owns PostgreSQL schema evolution and the API container applies migrations before Uvicorn starts.
- `lives` persists entity identity, lifecycle status, autonomy gate, revision, last action, and active execution metadata.
- `execution_events` records queued/running/paused/completed/failed/cancelled transitions with execution IDs, monotonic revisions, timestamps, and optional detail.
- A unique constraint prevents duplicate event revisions for the same execution.
- Reset clears the active execution pointer but preserves prior execution history.
- API tests now include a fresh-session persistence check.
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
- Semantic/episodic memory, cognition, goals, motivations, AI model routing, multi-agent collaboration, visual/audio perception, physics, and autonomous life loops are not implemented.
- API user authentication is not implemented. Compose services remain loopback-bound; do not expose them publicly.
- Autonomy remains disabled and activation is explicitly rejected.
- The MHR action registry remains session-scoped.
- WebSocket streaming is not implemented; the web client currently polls.

## CI evidence

The most recent previously inspected run (#479, commit `d13242365d4a60d86a007f8ca9dca225831cfcad`) reported all five jobs as failed but returned no step records or test logs. Earlier runs showed empty runner identity/step data, consistent with runner provisioning failure. This is not evidence that the code tests passed or that the code itself failed.

The persistence commits are newer than that inspected run. No readable CI execution result or independent local test result has yet been obtained for the persistence changes. The CI workflow now explicitly validates the Alembic migration before API tests, but that check remains unverified until a runner executes it.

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
