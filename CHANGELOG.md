# Changelog

## Unreleased

- Enforce a numerical-stability floor for finite-difference step size before calculating per-parameter-unit sensitivity values.


- Normalize finite-difference joint and mesh response magnitudes per parameter unit and validate every asset-bounded baseline pose coefficient before running either inference.
- Add regression coverage for unrelated out-of-range baseline coefficients and normalized sensitivity metrics.


- Add a bounded single-parameter finite-difference endpoint comparing baseline and perturbed MHR skeleton/mesh outputs, including joint transform deltas and vertex displacement metrics.
- Restrict experiments to asset-bounded pose parameters and explicitly label results as model-response evidence rather than anatomical or action verification.


- Expose the asset-derived MHR pose-parameter to per-joint transform-channel coefficient map (translation XYZ and quaternion XYZW) for review and calibration experiments.
- Reject non-finite parameter-transform matrices and test exact channel indexing and signed coefficients with deterministic fake-model fixtures.


- Correlate final action-frame evidence with the exact requested 204-value pose-parameter vector and returned skeleton topology using stable non-cryptographic fingerprints.
- Validate the complete returned skeleton hierarchy before recording final-frame evidence; retain explicit unverified status pending calibrated parameter-to-joint targets and tolerances.


- Capture final MHR deformation-response skeleton metadata (capture time, frame time, joint count, and root transform) as action execution evidence.
- Explicitly label final-frame pose verification as unverified until action-specific target skeletons and calibrated tolerances exist.
- Distinguish animation playback completion from verified target-pose completion in the 3D control UI.


- Add owner-scoped, model-family-specific MHR action registry persistence through authenticated API GET/PUT endpoints, optimistic revisions, and migration 0028.
- Validate MHR registry JSON server-side with bounded size, exact document/keyframe shapes, supported actions, timezone-aware review metadata, finite coefficient vectors, and explicit rejection of executable/unknown fields.
- Synchronize the 3D viewport registry with the owning life entity's cloud record, preferring cloud state and falling back to browser-local IndexedDB with a pending-sync status.
- Add API tests for owner isolation, bootstrap-token denial, revision conflicts, malformed vectors, unexpected fields, and pathological numeric JSON input.
- Document the server registry API, persistence model, and the distinction between structural validation, human attestation, and true action-semantic verification.

- Initialize the My Digital Life repository and document the architecture, safety boundaries, roadmap, and development workflow.
- Establish the first implementation milestone: browser-based 3D viewport and deterministic simulation API.
- Replace process-local life state with SQLAlchemy-backed persistence; use PostgreSQL in Docker Compose and SQLite for local development/tests.
- Add an Alembic initial schema migration for digital-life identity/state and append-only execution event history.
- Persist execution lifecycle events with per-execution revision uniqueness and retain history across life resets.
- Run database migrations before the API container starts and gate API startup on PostgreSQL health.
- Add an API persistence test and make CI validate the migration before running API tests.
- Document database setup, migration workflow, and the remaining memory/cognition roadmap boundaries.
- Add durable episodic, semantic, procedural, and autobiographical memory records with working/short-term/long-term tiers, optional expiry, confidence/importance, searchable content, recall tracking, and archive controls.
- Add memory API tests and document the current deterministic retrieval limits and future consolidation/vector-search milestones.
- Automatically convert completed, failed, and cancelled action outcomes into short-term episodic records; apply default working/short-term retention windows.
- Add persistent goal records with guarded status transitions and structured, approval-gated draft plans with ordered steps; plans are not executable.
- Add bounded motivational drive profiles (energy, social, safety, comfort, curiosity, competence) with reasoned updates and append-only revision history.
- Add a deterministic, explainable goal recommender that ranks proposed and active goals using weighted motivational-drive alignment; recommendations never execute plans.
- Add provider-neutral AI request/response contracts, mock and OpenAI-compatible providers, explicit task routing, and environment-based named provider configuration; no public model endpoint is exposed.
- Add typed perception, memory, planner, safety, and reflection agents with bounded sequential coordination; outputs require human review and cannot trigger side effects.
- Add a read-only, entity-scoped cognition context builder that selects relevant unexpired memories and supplies current drives and active goals with provenance.

- Add a durable cognition-cycle audit schema with per-role proposal records, provider/model/request metadata, latency, usage, review status, and Alembic migration 0005.
- Persist each completed agent proposal immediately and preserve completed work when a later role fails; redact raw exception details in stored failure metadata.
- Add an entity-scoped internal cognition audit reader and tests for successful cycles, failed-role retention, and cross-entity access rejection.
- Add an internal permission-gated human proposal review service with one-time approve/reject decisions, entity scoping, reviewer metadata, and separate durable review-event records; approval remains non-executable.
- Add Alembic migration 0006 for proposal review events and tests covering permissions, scope, decision conflicts, persistence, and the no-execution boundary.
- Add fail-closed bearer-token authentication for every life/data API route, constant-time token comparison, a minimum 32-character server-side secret, and public health-only access.
- Require the API secret in Docker Compose, document secure local secret generation, and add authentication boundary tests; per-user identity and browser login integration remain pending.
- Add a browser token-entry gate that keeps the shared API bearer token in memory only and attaches it to life API requests; invalid credentials return the UI to the locked state.
- Add bootstrap-authorized individual accounts, scrypt password hashing, signed eight-hour account tokens, current-account lookup, and per-user life-entity ownership enforcement.
- Add browser account login and account creation while keeping account tokens in memory only; document remaining identity-security hardening.
- Add persisted revocable user sessions, session-ID-bound signed tokens, per-request session validation, and server-side logout; add browser logout control.


- Add deterministic, entity-scoped memory consolidation candidates from repeated identical episodic evidence, preserving source memory IDs, evidence count, minimum confidence, and an idempotent fingerprint.
- Keep pending memory candidates separate from factual recall in the cognition context.
- Add owner-authorized, one-time approve/reject decisions with source revalidation and provenance-preserving semantic-memory promotion; no HTTP review route or AI-side approval is exposed.
- Add provider-neutral embedding contracts, an explicit OpenAI-compatible adapter, bounded JSON-vector storage, and lexical/hybrid retrieval with stale-vector invalidation and lexical fallback.
- Add explicit per-memory embedding indexing with content-hash caching; external provider calls are never triggered implicitly by the cognition cycle.


- Add an internal deterministic simulator-feedback engine with allowlisted event rules, provenance requirements, bounded drive adaptation, and verified goal-step progression.
- Persist each experience feedback with immutable before/after snapshots, applied rules, simulation observation IDs, and an idempotent external event key.
- Include recent simulated experience history in the cognition context without allowing LLM agents to mutate drives or goals.


- Add persistent simulation sessions, typed world objects, observation provenance, and allowlisted event records.
- Add an internal sandbox world service with explicit session transitions and event-to-drive feedback dispatch after same-simulation observation verification.
- Include a bounded, entity-scoped active-world snapshot in the cognitive context.


- Add durable simulation tick history and bounded deterministic kinematic movement with collision observation generation.
- Supply recent simulation tick and collision summaries to the cognition context.


- Add persisted articulated body rigs and versioned body pose history.
- Convert MHR global joint transforms to validated local rest transforms and propagate uniform scale through deterministic forward kinematics.
- Enforce configurable per-joint angular bounds and supply latest entity-scoped body pose snapshots to cognitive context.

- Add shortest-arc quaternion SLERP for continuous articulated motion between joint keyframes.

- Add persisted muscle actuator profiles, first-order activation dynamics, force-length force estimates, pennation scaling and auditable joint torque proposals.
- Include latest entity-scoped muscle activation and force state in cognitive context while keeping actuator output sandbox-only.

- Add bounded per-joint rotational dynamics driven by muscle torque proposals, with persisted angular state and validated body-pose updates.
- Supply joint angles, angular velocities and applied torque to cognition as entity-scoped proprioceptive context.

- Connect muscle activation, muscle force estimation, bounded joint torque integration and persisted body pose updates through one deterministic sandbox control step.

- Add sandbox rigid-body translation with gravity, static ground contact, bounded normal/friction impulses and root translation propagated into articulated joint transforms.
- Expose rigid-body position, velocity and ground-contact state to cognition as proprioceptive context.

- Add explicit segment-mass center-of-mass estimation, support-joint contact detection and signed support-polygon stability margin for cognition.

- Add human-review-only balance correction proposals with bounded joint rotation suggestions, pose freshness checks and cognition visibility.

- Add reviewer approval/rejection and one-time, revision-checked sandbox execution for balance-correction proposals; persist execution pose revision and expose review/execution audit state to cognition.

- Add review-gated approval/rejection and one-time sandbox application of balance corrections, with post-execution balance measurement and cognition-visible outcome records.
