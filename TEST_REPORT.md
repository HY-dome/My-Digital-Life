# Test and verification report

Last reviewed: 2026-12-25
Target branch: `develop`
Current verification status: **persistent life, memory, goals/plans, drives, AI adapters, proposal-only agents, integrated cognition cycles, durable cognition audit, internal proposal review, basic account authentication, and entity ownership committed; automated execution evidence still pending**

## Latest implementation

The API has moved from a process-local `_lives` dictionary to SQLAlchemy-backed records:

- PostgreSQL is the Docker Compose database; SQLite is the local development/test backend.
- Alembic owns PostgreSQL schema evolution and the API container applies migrations before Uvicorn starts.
- `lives` persists entity identity, lifecycle status, autonomy gate, revision, last action, and active execution metadata.
- `execution_events` records queued/running/paused/completed/failed/cancelled transitions with execution IDs, monotonic revisions, timestamps, and optional detail. Overlapping actions are rejected while an execution is queued, running, or paused.
- `memory_records` stores typed episodic, semantic, procedural, and autobiographical memories with working/short-term/long-term tiers, retention expiry, importance/confidence, structured context, recall counts, and archive status. Terminal action outcomes automatically produce short-term episodic records.
- `goals`, `plans`, and `plan_steps` persist goal status/progress and ordered draft plans. Plan and step approval are forced on; no plan executor exists.
- `drive_states` and `drive_events` persist six bounded motivational variables and an append-only revision history. These are abstract simulation signals; no automatic drive dynamics exists.
- The goal recommender ranks proposed/active goals with a deterministic 35% user-priority + 65% category-weighted drive-alignment score and returns its factors/rationale. It is advisory only and cannot execute plans.
- The AI adapter package supports mock and OpenAI-compatible providers, explicit per-task routing, named provider instances, and environment-only API secrets. No external model endpoint is exposed before API authentication and usage controls exist.
- Five typed cognitive roles and a bounded sequential coordinator accept only JSON proposals with mandatory human review and no side effects. A read-only context builder supplies scoped current state, drives, candidate goals, and non-expired/non-archived memories using lexical relevance. CognitionService now connects that snapshot to a fixed perception → memory → planner → safety proposal pipeline; reflection is added only when a concrete outcome is supplied. The service persists a cycle record before model execution, writes each completed proposal immediately, records a failed role with redacted error metadata, and marks the cycle completed or failed. Audit records include the context snapshot, supplied observations/outcome, provider/model/request ID, elapsed time, usage, proposal JSON, and pending review state. Failed role rows are marked `not_applicable`, not pending human review. An entity-scoped internal audit reader is available. No HTTP audit/review endpoint is exposed; authenticated review mutation, memory-candidate approval/promotion, automatic goal/drive dynamics, plan execution, and body execution remain unimplemented. A deterministic memory-consolidation service now creates pending semantic candidates only from repeated identical episodic evidence, retaining exact source IDs; it never promotes them automatically. Vector retrieval remains lexical-only.
- A unique constraint prevents duplicate event revisions for the same execution.
- Reset clears the active execution pointer but preserves prior execution history.
- API tests now include review permission enforcement, entity scoping, one-time final decisions, review-event persistence, and approval-without-execution checks, in addition to a fresh-session persistence check, single-active-execution enforcement, memory create/search/recall/archive/expiry/timezone/action-outcome capture cases, goal lifecycle transitions, approval-gated plan creation, bounded drive-state updates with audit history, deterministic drive-aware goal ranking, provider-neutral AI routing/adapter contracts, typed proposal-only agent coordination, read-only scoped cognition context assembly, and integrated cognition-cycle orchestration with optional outcome-grounded reflection.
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
- Typed memory records, goal records, bounded drive profiles, deterministic goal ranking, provider-neutral AI adapters, typed proposal-only agents, and read-only context assembly are implemented but not yet validated by a functioning test runner. Automatic memory formation, embeddings/vector retrieval, automatic drive dynamics, authenticated API exposure for cognition cycles, memory-candidate review/promotion, plan execution, visual/audio perception, physics, and autonomous life loops are not implemented. Durable cognition audit and deterministic pending memory-consolidation candidates are implemented but await runtime verification. The cognition-cycle service is an internal orchestration component, not a public API endpoint.
- Individual account registration/login, signed eight-hour access tokens, per-entity ownership checks, and server-side logout revocation are implemented; runtime verification remains pending. Password reset, email verification, login rate limiting, MFA, bulk revocation, expired-session cleanup, and fine-grained roles are not implemented. Compose services remain loopback-bound; do not expose them publicly.
- Autonomy remains disabled and activation is explicitly rejected.
- The MHR action registry remains session-scoped.
- WebSocket streaming is not implemented; the web client currently polls.

## CI evidence

The latest inspected completed workflow run is #641 for commit `23281f687491485f77eea051ee4d99c59b719005`. All five jobs concluded `failure`, but the job-steps API returned an empty step list for every job. Runs #639 and #640 showed the same result. These workflow conclusions provide no test output and do not establish whether the source code passes or fails. The same runner-provisioning pattern was observed on runs #609, #599, #564, #562, #558, #549, #534, #522, #507, #496, and #479. No test output was produced, so these results do not establish whether the source code passes or fails.

The persistence, memory, cognition, AI adapter, agent, context, integrated cognition-cycle, durable audit, and proposal-review and API authentication changes therefore remain unverified by an executing CI runner. The workflow now explicitly validates Alembic migrations before API tests, but that check has not yet produced execution evidence. No independent local test result has been obtained in this session. Tests for cognition-cycle persistence, entity-scoped audit reads, partial-failure retention, and permission-gated proposal review were added, but have not been executed. Push workflow run #657 was created for the documentation update commit; the API and MHR-contract jobs concluded failure with empty step lists, while the remaining jobs were still queued when inspected. Run #654 also reported all five jobs as failure with no step data. These results provide no test execution output and cannot be treated as source-code test failures or passes.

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


## API authentication update (superseded by individual account login below)

- Added a fail-closed bearer-token middleware for all `/api/v1/*` routes. The configured server-side `API_AUTH_TOKEN` must be at least 32 characters; missing/short configuration returns HTTP 503, and missing/invalid bearer credentials return HTTP 401. `/health` remains public for container health checks.
- Docker Compose now requires the API token environment variable. The example environment and deployment guide describe generating a unique secret. The token must never be embedded in browser bundles or committed.
- Added authentication tests for public health, missing credentials, invalid credentials, missing server configuration, and valid credentials. Existing API test clients now supply the CI test token.
- At initial implementation time, the browser used a shared-token entry gate. This was subsequently replaced by individual account login and entity ownership below.
- CI run #670 for the authentication test commit reported all five jobs as failure, but each job returned an empty step list and no downloadable job logs (the API job log endpoint returned BlobNotFound). This provides no evidence that any test command ran. Authentication and prior code changes remain unverified by CI.


## Browser API token entry (superseded by account login below)

- Added a password-style token entry gate to the web control center. The token remains in React component memory only, is not persisted in localStorage/sessionStorage, and is attached to API requests using the Authorization bearer header.
- A 401 response clears the in-memory token and returns the UI to the locked entry screen.
- This was a temporary shared-token interface and has been replaced by the individual account interface described below.


## Deployment configuration correction

- Set the example `WEB_PORT` to `8080`, matching the documented browser URL and the container smoke-test target. The previous example value of `5173` conflicted with both.
- CI run #680 for the browser token integration commit again reported all five jobs as failure with empty step lists and no downloadable job logs. No test/build command execution can be confirmed.


## Individual accounts and entity ownership

- Added a `users` table and nullable `lives.owner_user_id` foreign key. Existing unowned records remain available to the trusted deployment administrator; newly created records under an account token are assigned to that account.
- Added bootstrap-authorized account creation, scrypt password hashing, signed HMAC-SHA256 eight-hour access tokens, login, and current-account lookup.
- API middleware now accepts either the privileged deployment token or a valid active-user token. User-token requests receive an owner-scoped `_get_life` lookup across all existing life data routes; cross-account entity reads are returned as 404.
- Added browser login and account-creation forms. Account access tokens are held in component memory and are not persisted to browser storage. Account creation requires the deployment bootstrap token.
- The shared `API_AUTH_TOKEN` remains a privileged deployment-admin credential and can access all entities; it must remain secret. It also signs account tokens, so rotating it invalidates existing sessions.
- Added tests for bootstrap enforcement, account login, invalid token rejection, and cross-user entity isolation. Proposal-review tests now send the shared test credential.
- Remaining security work: password reset, email verification, revocation, rate limiting, MFA, fine-grained roles, and HTTPS deployment. These are not implemented.
- CI runner execution is still unverified; no test result is marked as passed.


## CI workflow authentication correction

- Updated the container smoke test to send the configured bearer token when creating a life entity. The workflow job supplies a dedicated non-production CI token, overriding the example environment value.
- Workflow run #705, triggered by the CI workflow update, concluded failure for all five jobs. Each job returned no step list and no log URL, so no command execution can be verified. Later account/auth commits have not yet produced a readable test run in the connector results.


## Latest CI runner check — run #714

- Run #714 was created for the account-authentication and CI smoke-test update.
- At the latest inspection, all five jobs (API, web, containers, MHR contract, and human-asset audit) had concluded failure, but every job returned an empty step list and no log URL.
- This is consistent with the earlier runner/provisioning issue: there is no readable evidence that migration, pytest, TypeScript build, or container smoke-test commands executed.
- The new account-authentication, ownership migration, frontend login, and test changes therefore remain unverified. Do not interpret this run as a source-level test failure or a pass.


## Revocable account sessions

- Added a persisted `user_sessions` table with unique session IDs, user ownership, expiry timestamps, and a revocation flag.
- Signed account tokens now carry a session ID (`jti`). Each authenticated API request verifies the token signature/expiry and checks the corresponding active server-side session and user record.
- Added `POST /api/v1/auth/logout` to revoke the current session immediately. The browser control center now calls this endpoint before clearing its in-memory token.
- Added a test for immediate server-side revocation. The token-expiry test was updated for the session identifier.
- Session lifetime remains eight hours. Password reset, email verification, login rate limiting, MFA, bulk revocation, and expired-session cleanup remain unimplemented.
- Migration `0008_user_sessions` follows `0007_user_ownership`.


## Latest CI runner check — run #725

- Run #725 was created for the session-revocation test update.
- All five jobs (API, web, containers, MHR contract, and human-asset audit) concluded failure, but all returned empty step lists and no log URLs.
- No migration, pytest, TypeScript build, or container command output was available. The new persisted-session migration, logout route, and browser logout remain unverified by an executing runner.


## Evidence-grounded memory consolidation — implementation update

- Added a durable pending-candidate table and Alembic migration `0009_memory_consolidation` after `0008_user_sessions`.
- The deterministic service scans at most 500 non-archived, non-expired episodic records for one entity and proposes a semantic-memory candidate only when at least two records have identical content after case/whitespace normalization.
- Every candidate retains exact source memory IDs, evidence count, minimum source confidence, and a stable fingerprint for idempotency.
- The service does not consume model-generated text, rewrite or archive source memories, or promote candidates into long-term memory. Candidate status remains pending.
- Tests cover exact-repeat evidence, archived/expired exclusion, entity isolation, idempotency, and the no-promotion invariant. These tests have been added but are not claimed as executed; CI runner output remains unavailable.

## Latest CI runner check — run #742

- Push workflow run #742 was triggered by commit `8ce397e459105ed3d687c4058f99747a2e201fc1` on `develop`.
- All five jobs (API, web, containers, MHR contract, and human-asset audit) concluded `failure`; the jobs endpoint returned `steps: null` and `logs_url: null` for every job.
- This run does not provide evidence that the new migration, Python tests, web build, or container checks executed. Do not interpret the workflow conclusion as a source-code test failure or a pass.
- At this check, `develop` was 762 commits ahead of `main` and 0 behind. `main` was not changed or merged.

## Cognition context — pending memory candidate boundary

- The read-only cognition context now exposes pending consolidation candidates in a separate `pending_memory_candidates` collection, including their source memory IDs, evidence count, confidence, and explicit `pending_review_not_a_fact` marker.
- Pending candidates are not included in `relevant_memories`; this prevents unreviewed candidate text from being presented to agents as established memory.
- Added a context test for the separation and provenance marker. It is committed but not verified by an executing test runner.

## Latest CI runner check — run #748

- Push workflow run #748 was triggered by the current `develop` update. All five jobs concluded `failure`, with `steps: null` and `logs_url: null` for every job.
- No migration, pytest, TypeScript, asset-audit, MHR-contract, or container command output was available. The run therefore does not establish whether the source changes pass or fail.
- At inspection, `develop` was 768 commits ahead of `main` and 0 behind. `main` remains untouched.


## Owner-authorized memory review — implementation update

- Added migration 0010_memory_candidate_decisions and an append-only decision record with a unique one-decision-per-candidate constraint.
- Added an internal review service that authorizes only the account owning the life entity; no HTTP review endpoint was opened.
- Approval revalidates source IDs, same-entity ownership, episodic type, archive/expiry state, and content fingerprint. It then writes a long-term semantic memory with exact provenance and the decision record in the same transaction.
- Rejection records the decision but does not promote a memory. AI agents cannot make decisions.
- Added tests for owner approval, outsider rejection, rejection without promotion, expired evidence, and duplicate decisions. Tests are committed but have not been executed with readable CI output.


## Latest CI runner check — run #756

- Push workflow run #756 was triggered by the memory review implementation. All five jobs concluded `failure`, but the jobs endpoint returned `steps: null` and `logs_url: null` for every job.
- There is no readable evidence that migration 0010, API tests, or other CI commands executed. The review service and migration remain unverified; this run is neither a test pass nor evidence of a source-level failure.
- The memory decision log is append-only by application contract only. Direct database modification is not prevented; database triggers and cryptographic tamper evidence remain future work.
- At inspection, `develop` was 776 commits ahead of `main` and 0 behind. `main` remains unchanged.


## Embedding and hybrid retrieval foundation — implementation update

- Added a provider-neutral embedding protocol, explicit OpenAI-compatible embeddings adapter, and deterministic mock provider for tests.
- Added portable JSON-vector persistence with provider/model/dimension metadata and entity-scoped indexes. No pgvector extension or database capability is assumed.
- Added bounded hybrid retrieval: lexical relevance remains the fallback; semantic cosine similarity is used only when a caller supplies a query vector and matching provider/model vectors exist.
- Archived and expired memories are excluded, and vector lookup is scoped to the requested entity/provider/model.
- This foundation does not automatically send memories to an external embedding provider, does not add an HTTP endpoint, and does not yet index memory content automatically. Provider invocation requires an explicit caller and configuration.
- Tests cover adapter parsing, invalid vector rejection, deterministic mock behavior, hybrid ranking, and lexical fallback. They are committed but remain unverified until CI provides readable execution logs.


## Hybrid retrieval integration follow-up

- Added an explicit per-memory embedding indexer with content-hash caching; unchanged memories do not trigger another provider call.
- Cognition context can now accept a caller-supplied query vector and use hybrid ranking. Without a vector, it preserves lexical-only behavior. No model provider is invoked implicitly.
- Retrieval ignores stale, dimension-mismatched, malformed, or zero-norm stored vectors and falls back to lexical scoring for those records. Archived and expired records remain excluded.
- The provider, indexer, retrieval, and context integration tests have been added. They are not claimed as executed because CI has not returned readable steps or logs.


## Latest CI runner check — run #777

- Push workflow run #777 was triggered after the memory embedding model declaration was corrected and the portable vector table was added.
- All five jobs concluded `failure`; each returned `steps: null` and `logs_url: null`. There is still no command-level evidence for migrations, API tests, frontend build, asset audit, MHR tests, or container checks.
- The latest source inspection confirms the ORM now contains MemoryEmbeddingRecord and a syntactically complete UserSessionRecord declaration. This is a source inspection, not a substitute for a successful Python compile or migration run.
- At inspection, `develop` was 797 commits ahead of `main` and 0 behind. `main` remains untouched.

## Retrieval integrity follow-up

- Hybrid retrieval tests now use actual SHA-256 fingerprints of indexed memory text; stale vectors are ignored when memory content changes.
- Added coverage for indexer refresh after content changes and lexical fallback for stale vector hashes. External embedding providers are opt-in and receive memory text only when an explicit caller invokes the indexer.


## Documentation reconciliation

- Updated README and CHANGELOG to describe the evidence-grounded memory review and opt-in hybrid retrieval foundations.
- Clarified that individual session logout revocation exists while broader account hardening remains incomplete.


## Latest available CI evidence — run #786

- Run #786, triggered during the embedding and memory-review hardening changes, has now completed with all five jobs reporting `failure`.
- Every job again returned `steps: null` and `logs_url: null`; no test or build command output can be inspected. The result does not prove a source-level failure and cannot be counted as a pass.
- The latest documentation-only follow-up commit has no associated push run returned by the workflow lookup. The latest code changes therefore remain unverified by a readable CI execution.
- At this inspection, `develop` is 809 commits ahead of `main` and 0 behind. No merge to `main` was performed.


## Latest CI runner check — run #793

- Run #793 was triggered after making the memory-focused test modules initialize the SQLite schema explicitly, so each file can be run independently.
- All five jobs again concluded `failure`; every job returned `steps: null` and `logs_url: null`. No command output is available to determine whether migration 0011 or the new test suites executed.
- The result is not a source-level test failure diagnosis and is not a pass. Runtime verification remains blocked by missing GitHub Actions job logs/steps.
- Current branch comparison: `develop` is 813 commits ahead of `main`, 0 behind. No merge was performed.


## Simulation experience feedback engine

- Added migration `0012_experience_feedback` and `ExperienceFeedbackRecord` with unique entity/event identity, simulator provenance, evidence references, drive before/after snapshots, goal progress before/after, and applied rule deltas.
- Added an internal deterministic feedback service with a strict event allowlist, bounded drive changes, mandatory simulation/observation IDs, payload-exact idempotency, and a maximum 0.25 goal-progress increment per verified active-goal step.
- Each accepted event updates drive state, appends a `DriveEventRecord`, optionally advances an active goal, and writes its feedback audit in one database transaction.
- Cognition context now includes the latest eight simulated feedback records with evidence and state transitions.
- Added focused tests for drive adaptation, replay idempotency, payload collision rejection, goal completion, provenance validation, and cognition-context visibility.
- These tests and the PostgreSQL migration have not been executed in a readable CI environment; implementation status is not a test-pass claim.


## CI run #809

- The push workflow for the experience-feedback implementation completed with all five jobs marked `failure`.
- The GitHub Jobs API returned `steps: null` and `logs_url: null` for every job. This provides no evidence that any test, migration, build, or audit command ran; it is neither a verified pass nor a source-level failure diagnosis.


## Persistent simulation world foundation

- Added migration `0013_simulation_world` and durable simulation sessions, world objects, observations, and allowlisted simulation event records.
- Added internal world services for session creation/state transitions, object registration, observation capture, and event ingestion.
- Event ingestion validates that every referenced observation exists and belongs to the same entity and simulation, persists the event before applying deterministic drive/goal feedback, and is idempotent for exact event replays.
- Cognition context now includes a bounded snapshot of the latest active simulation: up to 20 objects, 12 observations, and 12 events, scoped to the current life entity.
- Added tests for persistence, cross-simulation provenance rejection, event replay, drive feedback, state transitions, and entity-scoped world context.
- These tests and migration 0013 have not yet been verified by readable CI or a controlled local test run.


## Deterministic world stepping

- Added migration `0014_simulation_ticks` and durable per-simulation tick records.
- Added a fixed-step kinematic update service with a maximum 1-second delta, maximum 100 active objects, bounded velocity and coordinate values, and deterministic object ordering.
- Moving objects use an explicit velocity vector in object properties. Overlapping collision radii generate persisted collision observations and tick audit records.
- Cognition context includes the latest five world ticks, including object position changes and collision summaries.
- Added tests for movement, collision observation creation, and invalid time-step/velocity bounds. Runtime execution remains unverified because CI jobs still provide no step logs.


## CI run #831

- Run #831 completed with all five jobs marked `failure`.
- The job API again returned no step details and no log URLs for any job. This remains a runner/provisioning or workflow-startup diagnostic gap; it is not evidence that the new API tests or Alembic migration failed at source level.
- Migration chain now extends through `0014_simulation_ticks` (`0014` depends on `0013_simulation_world`, which depends on `0012_experience_feedback`). No runtime migration result is available.


## Articulated body kinematics foundation

- Added migration `0015_articulated_body` for validated body rig definitions and append-only pose revisions.
- Added deterministic rig registration with one-root, unique-name, bounded-joint, finite-transform, and acyclic-hierarchy validation.
- Added MHR global-to-local transform conversion using meter units, XYZW quaternions, and multiplicative uniform scale.
- Added forward kinematics, bounded Euler-axis joint limits, limit-hit records, and persisted local/global pose snapshots.
- Cognition context now reads up to five articulated rigs and their latest pose snapshots from the active simulation, scoped to the current entity.
- Added tests for FK, joint limit clamping, pose persistence, MHR conversion, invalid hierarchies, and cross-entity access. Execution and migration upgrade remain unverified pending readable CI logs.
- This is a kinematic skeleton layer only; no muscle model, inverse kinematics, contact solver, or real-world actuator is enabled.


## CI run #845

- Run #845 completed with all five jobs (`api`, `mhr-contract`, `web`, `human-asset-audit`, `containers`) marked `failure`.
- GitHub returned `steps: null` and `logs_url: null` for every job. The workflow definition contains normal checkout/setup/install/test/build steps, but none were exposed in the job response. The run therefore cannot validate or diagnose the source changes; do not interpret this as a test assertion failure.
- Articulated-body migration `0015_articulated_body` extends `0014_simulation_ticks`. The new rig, pose, MHR conversion, FK, joint-limit and cognition-context tests are committed but not yet confirmed as executed.

- Added shortest-arc quaternion SLERP for matching joint keyframes, with normalized endpoints, antipodal quaternion handling, and bounded interpolation alpha. Added midpoint, endpoint, sign-equivalence, and input-mismatch tests; execution remains pending CI evidence.


## CI run #852 (in progress at inspection)

- The API, MHR contract, containers, and human-asset-audit jobs were already marked `failure`; the web job was still queued.
- The four completed jobs returned empty step arrays and no log URLs. No source-level test or migration error can be identified from this run. The overall run had not yet reached a verified completion state at inspection.


## Muscle actuation foundation

- Added migration `0016_muscle_actuation` with bounded muscle profile definitions and append-only activation frames.
- Added `muscle_dynamics.py`: explicit muscle-to-joint attachment configuration, first-order activation dynamics, a smooth isometric force-length approximation, pennation scaling, and torque-vector aggregation by target joint.
- Every frame records excitation, activation, musculotendon length, normalized fiber length, force and torque. The service requires a current persisted body pose and a running entity-owned simulation.
- Muscle state is now included in the entity-scoped cognition context, with at most 64 profiles per rig.
- Added tests for activation time response, force/torque calculation, persistence, invalid excitation, missing pose, invalid time step and cross-entity access. CI execution remains unverified until job logs contain actual steps.
- This is an intentionally simplified sandbox actuator approximation, not a clinically validated Hill-type muscle model or a full body dynamics solver. Its torque outputs are proposals only and are not applied to joints or external actuators.


## Rotational joint dynamics foundation

- Added migration `0017_joint_dynamics` for per-joint diagonal inertia, viscous damping, torque/speed bounds and revisioned angular state.
- Added `joint_dynamics.py`: consumes latest muscle activation torque proposals, saturates torque, integrates bounded angular velocity and angle with a semi-implicit Euler step, applies configured joint-angle limits, and produces a new persisted body pose.
- Joint dynamics are explicitly configured per joint; no guessed anatomical inertias are silently assigned.
- Cognitive context now includes latest entity-scoped muscle state and joint angle/velocity/torque state for proprioceptive reasoning.
- Added tests for muscle-to-joint torque integration, saturation, pose revision updates, invalid parameter bounds and cross-entity access. Test execution remains pending readable CI steps/logs.
- This is a simplified diagonal-inertia sandbox rotational model, not full multibody biomechanics. It omits translational dynamics, contact constraints, balance, tendon velocity effects and validated human inertial parameters; no external actuator is connected.

- Added `step_body_control` as the deterministic sandbox bridge: one bounded timestep updates muscle excitation/activation, computes force and torque, advances configured joint rotational dynamics, and persists the resulting body pose. The combined-loop test now exercises this complete path.


## CI run #880

- All five jobs (`web`, `containers`, `human-asset-audit`, `mhr-contract`, `api`) were marked `failure` by GitHub.
- Every job response contained `steps: null` and `logs_url: null`; there is no command output or test failure detail to inspect. This is not evidence that the new muscle/joint-dynamics tests failed, nor evidence that they passed.
- CI runs #881 and #882 were queued when inspected. Final validation of migrations `0016_muscle_actuation` and `0017_joint_dynamics`, and all newly added Python tests, remains pending readable runner output.

- Follow-up check: runs #881 and #882 subsequently completed with all five jobs marked `failure`; their job responses also contain no steps and no log URLs. The repeated runner-level opacity remains unresolved, so source-level validation is still unknown.


## Rigid-body translation and ground-contact foundation

- Added migration `0018_rigid_body_motion`, including a nullable `body_poses.root_position_m` field for backwards-compatible world-space root translation, plus rigid-body profile and frame tables.
- Added `rigid_body_physics.py` with explicit mass, collision-radius, restitution and friction configuration; bounded gravity integration; a static horizontal ground plane; non-penetration clamping; normal impulse and bounded Coulomb-style tangential friction estimates.
- `apply_body_pose` now persists root translation and offsets every joint's world-space transform, so whole-body translation is reflected in the articulated skeleton rather than only in a separate scalar.
- Cognition context now includes root position, linear velocity, mass/radius and ground-contact state for each configured rigid body.
- Added tests for free-fall integration, transformed joint positions, ground penetration correction, normal impulse, friction impulse, context visibility, parameter bounds and entity isolation. These tests have been authored but not yet verified by a CI run with readable steps/logs.
- Scope is intentionally limited to a single body's translational motion and a static plane. It is not a full 3D contact solver: no body-body collision, angular rigid-body integration, articulated contact constraints, center-of-mass estimation from real anatomy, or validated mass distribution is included.


## CI runs #892–#895

- Each of these four runs completed with all five jobs marked `failure`.
- Every job again returned `steps: null` and `logs_url: null`; no runner command output is available.
- The rigid-body physics tests and migration `0018_rigid_body_motion` therefore remain unverified. The status is not interpreted as a source test failure or a successful test run.


## Center-of-mass and balance estimation foundation

- Added migration `0019_body_balance` for explicit segment mass distributions, support-joint configuration and append-only balance frames.
- Added `body_balance.py`: computes whole-body center of mass from user/configured segment masses and local COM offsets transformed through the latest articulated pose; detects support-joint contacts against the configured ground plane; builds a 2D convex support hull and computes a signed stability margin.
- Balance results are persisted with the source pose revision and exposed to cognition as `stable`, `stability_margin_m`, center of mass and observed support contacts.
- Added tests for two-foot support geometry, centered and out-of-support COM, mass validation, cross-entity access and cognitive-context visibility. CI validation is still pending because the runner has repeatedly returned failed jobs without step summaries or logs.
- This is an explicit-parameter static balance estimate, not a dynamic balance controller. Segment masses, local COM offsets and support joints must be configured; it does not infer anatomy, solve foot-ground friction, predict falls, or generate corrective motion.


## CI runs #902–#909

- These eight runs were triggered by the recent rigid-body and balance commits. Each completed with all five jobs marked `failure`.
- For run #909, the API job's direct step lookup returned an empty list, and downloading its job log returned a `BlobNotFound` response. The run-level metadata confirms a push-triggered run, but provides no runner step output.
- The repeated immediate failures with empty steps/logs strongly indicate a GitHub Actions runner/provisioning or job-start issue rather than a reported test assertion. This remains an evidence-based suspicion, not a proven root cause. No code test or migration is claimed as passing.


## Review-gated balance correction proposals

- Added migration `0020_balance_control` and append-only `balance_control_proposals` records with source balance/pose revisions, target joint, bounded quaternion/Euler correction, stability margin, and pending/approved/rejected review state.
- Added `propose_balance_correction`: it requires a running simulation, matching entity-owned rig/profile, a fresh balance evaluation tied to the latest pose, and a known control joint. It projects the COM onto the support hull, estimates a bounded corrective rotation using configured gain and maximum angle, and stores a pending proposal.
- Stable bodies return `no_correction_needed`; stale balance frames are rejected. The proposal function does not modify the pose, call actuators, or authorize side effects.
- Cognition context now exposes the latest proposal as read-only data. Added tests for bounded pending proposals, unchanged pose revision, stale-pose rejection, unknown joints, stable no-op, persistence and cognition visibility.
- These tests and migration remain unverified until GitHub Actions provides readable runner steps/logs.


## Balance correction review and sandbox execution

- Added migration `0021_balance_execution` to record the executed pose revision and execution timestamp, and to distinguish executed proposals from pending, approved and rejected proposals.
- Added `review_balance_correction`: only pending proposals can be approved/rejected; the reviewer identity and note are persisted; review is rejected if the source pose or balance frame has changed.
- Added `execute_approved_balance_correction`: requires an approved proposal, running simulation, matching entity ownership and unchanged source pose/balance revisions. It composes the bounded correction with the current joint rotation, applies it through the existing joint-limit-aware kinematics path, and atomically records the executed status and resulting pose revision.
- Added tests for approve-without-motion, explicit execution, double-execution prevention, rejection, stale approval and cross-entity isolation. The tests are authored but not yet verified by a runner with readable output.
- Execution is confined to the persisted sandbox skeleton pose. It does not activate external actuators or claim physically valid balance recovery. After applying a correction, the service immediately records a new balance evaluation and reports whether the measured static margin improved; a non-improving result is reported rather than hidden.


## CI runs #940–#945

- Runs #940–#943 completed with all five jobs marked `failure`; direct job lookup for #943 returned `steps: null` and `logs_url: null` for every job.
- Runs #944 and #945 were queued at the earlier check; run #946 subsequently completed with all five jobs marked `failure`, again with no step summaries or log URLs. No usable runner output was available to validate migration `0021_balance_execution` or the new review/execution tests.
- The status remains **unverified**. Empty step/log metadata does not establish that the source tests failed, and no test pass is claimed.


## Human-reviewed balance correction and measured outcome loop

- Added explicit review decisions for correction proposals: only pending proposals can be approved/rejected, and review is scoped to the owning entity and simulation. The review operation does not change body pose.
- Added explicit sandbox execution for approved proposals. It rechecks the exact source pose/balance revisions, applies one bounded joint rotation to the named rig joint, marks the proposal executed, and remeasures balance immediately. Repeated execution is rejected.
- Added outcome persistence: post-balance revision, stability margin after execution, improvement flag and evaluation note. The outcome evaluator reuses the fresh execution-time measurement rather than creating duplicate balance frames, and is idempotent.
- Added tests for approval/rejection, unchanged pose during review, sandbox-only execution, stale-state rejection, cross-entity isolation, duplicate-execution prevention, measured margin comparison and cognition visibility. CI remains unverified until a run exposes readable job steps/logs.
- Review and execution are internal service functions only; no public HTTP review/apply endpoint has been introduced. The reviewer identifier is an audit label, not an authentication mechanism.


## CI run #956

- Run #956 completed with all five jobs marked `failure`.
- The API, web, containers, MHR-contract and human-asset-audit jobs all returned `steps: null` and `logs_url: null` again.
- This run predates the final model-field reconciliation for post-correction outcomes. It provides no evidence that the migrations or new tests executed. CI verification remains pending; no passing status is claimed.
