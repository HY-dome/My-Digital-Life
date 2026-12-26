# Roadmap

## v0.1.0 — Browser prototype and safe runtime
- [x] Repository foundation and initial API/client scaffold
- [x] Explicit autonomy-off default and synchronous pause/stop commands in prototype API
- [ ] Install/build verification with readable test output
- [ ] Add a properly licensed rigged GLB/glTF human asset and record its provenance
- [x] Three.js GLTF loader and orbit/zoom viewer integration (model asset still pending)
- [ ] WebSocket event stream and persistent snapshots
- [ ] Verified Docker Compose end-to-end smoke test

## v0.2.0 — Human representation
- Skeleton and animation retargeting
- Facial expression interface
- Model LOD and asset provenance

## v0.3.0 — Cognition and memory
- [ ] PostgreSQL life-state and execution-event persistence (implemented; runtime verification pending)
- [ ] Typed durable memory records, retention, and lifecycle API (implemented; runtime verification pending)
- [ ] Persistent goals and approval-gated draft plans (implemented; runtime verification pending)
- [x] Bounded motivational drive state and audit history (runtime verification pending)
- [x] Deterministic simulator feedback rules for drive adaptation and verified goal progress (runtime verification pending)
- [x] Explainable drive-aware goal ranking (runtime verification pending)
- [ ] Provider-neutral multi-model adapters (adapter/router foundation implemented; external model integration and runtime verification pending)
- [ ] Typed proposal-only agent roles and bounded coordinator (implemented; runtime verification pending)
- [ ] Read-only entity-scoped memory/goal/drive context builder (implemented; runtime verification pending)
- [ ] Internal cognition-cycle orchestration: perception → memory → planner → safety; outcome-grounded reflection (implemented; runtime verification pending)
- [ ] Durable cognition-cycle/proposal audit records and entity-scoped audit reader (implemented; runtime verification pending)
- [ ] Authenticated human review workflow with append-only decision events (internal permission-gated service, individual accounts, and entity ownership implemented; reviewer-role assignment, HTTP review endpoints, and database-level tamper evidence pending)
- [x] Basic per-user accounts, signed eight-hour access tokens, and per-entity ownership checks (runtime verification pending)
- [ ] Password reset, email verification, bulk session revocation/cleanup, login rate limiting, MFA, and fine-grained roles (individual logout revocation implemented)
- [x] Deterministic evidence-grounded consolidation candidate generation (identical repeated episodic evidence only; approval/promotion pending)
- [x] Keep pending memory candidates separate from factual recall in cognition context
- [x] Owner-authorized append-only memory-candidate decisions and provenance-checked promotion service (internal service only; HTTP workflow pending)
- [x] Connect cognition context to optional semantic memory retrieval and recent simulation feedback history
- [ ] Provenance-aware body perception snapshots for the perception agent (implemented; CI/runtime verification pending)
- [ ] Connect agents to independent deterministic cognition safety review (implemented; CI/runtime verification pending)
- [x] Provider-neutral embedding contract, explicit per-memory indexing, and bounded JSON-vector hybrid retrieval adapter (no pgvector extension assumed)
- [x] Optional hybrid retrieval integrated into cognition context; lexical-only remains default
- [x] Embedding privacy, explicit external-provider opt-in, and stale-vector invalidation documented
- [ ] pgvector-backed indexing and semantic retrieval at scale

## v0.4.0 — World
- [x] Persistent simulation sessions, entity-scoped world objects, and observation/event provenance (runtime verification pending)
- [x] Deterministic simulation event ingestion connected to drive/goal feedback (runtime verification pending)
- [x] Bounded active-world snapshot supplied to cognition context (runtime verification pending)
- [x] Deterministic fixed-step kinematic movement and collision observation history (runtime verification pending)
- [ ] Local scene rendering, collision and navigation
- Optional CesiumJS Earth view
- Weather, lighting, and time interfaces

## v0.5.0 — Body dynamics
- [ ] Articulated rig persistence, MHR global-to-local conversion, joint limits, forward kinematics and quaternion keyframe interpolation (implemented; CI verification pending)
- [ ] Bounded muscle actuator approximation, activation dynamics, force-length response and auditable joint torque proposals (implemented; CI verification pending)
- [ ] Bounded per-joint rotational dynamics driven by muscle torque proposals, with persisted angles/velocities and pose updates (implemented; CI verification pending)
- [ ] Physics adapter and validated joint/action mapping
- [ ] Bounded muscle-excitation action previews with exact-plan hash and revision-gated approval checks (implementation and tests committed; CI/runtime verification pending)
- [ ] Owner-scoped persistent body action plans, one-time review, revision-guarded checkpointed sandbox execution, pause/resume/cancel, atomic single-step control, provenance-aware feedback, and independent deterministic safety gate (implementation committed; CI/runtime verification pending)
- [ ] Balance, contact, and manipulation experiments
- [ ] Authenticated sandbox bootstrap and revision-guarded MHR skeleton snapshot synchronization from the browser (implementation committed; CI/build/end-to-end verification pending)
- [ ] Verify real MHR asset inference and browser deformation using license-approved assets (assets not bundled; runtime verification pending)

## v0.6.0 — Perception and speech
- [ ] Voice input/output and perception interfaces (basic browser voice command adapter implemented; broader speech/perception verification pending)
- [ ] User-visible permission and recording controls (partial controls exist; end-to-end privacy/permission review pending)

## v0.7.0 — Learning
- Skill library, episodic recall, evaluation and rollback

## v0.8.0 — Bounded autonomy
- Sandbox-only routines
- Explicit autonomy switch, budgets, audit trail, pause/stop guarantees

## v0.9.0 — Integration
- End-to-end scenarios, resilience, performance, security

## v1.0.0 — Release
- Verified install/deploy documentation
- License and asset audit
- Reproducible release build and test report

Roadmap checkboxes represent verified work only. Implemented work without reproducible test evidence remains unchecked.


- [x] Single-body translational sandbox physics: explicit mass/radius, gravity, static ground contact, restitution/friction impulses and root translation propagated into joint world transforms (implementation committed; CI verification pending).
- [ ] Multi-body collision detection, contact manifolds, articulated contact constraints and validated center-of-mass/mass distribution.

- [x] Explicit segment-mass center-of-mass estimation and support-polygon stability margin (implementation committed; CI verification pending).
- [ ] Dynamic balance controller: foot contact constraints, center-of-pressure estimation, corrective posture planning and fall recovery.

- [x] Review-only balance correction proposals with source-revision freshness checks and bounded joint rotation suggestions (implementation committed; CI verification pending).
- [ ] Human review endpoint and approved-proposal application with authorization, ownership, stale-state recheck and append-only decision audit.

- [x] Generate bounded balance-correction proposals from a fresh static balance frame; persist proposals for review.
- [x] Record approve/reject decisions and require an explicit, separate sandbox execution call; prevent stale and duplicate execution (implementation committed; CI verification pending).
- [ ] Closed-loop balance recovery: use measured post-correction results to choose among alternative corrections, roll back unsafe sandbox poses, and learn stable gait policies.

- [x] Human-reviewed approval/rejection and one-time stale-checked sandbox application of balance correction proposals, followed by measured balance re-evaluation (implementation committed; CI verification pending).
- [ ] Authenticated reviewer identity/roles, public review workflow, and tamper-evident audit chain.
