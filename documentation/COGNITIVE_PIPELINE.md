# Integrated Cognitive Pipeline

## Purpose

CognitionService connects the entity-scoped database context builder to provider-neutral, proposal-only cognitive agents. It is an internal application service, not a public HTTP endpoint. It does not grant an agent direct execution authority.

## Cycle

1. Build a read-only snapshot for exactly one entity: life status and autonomy gate, motivational signals, goals, memories, recent simulation evidence and bounded body/world context.
2. Pass bounded, JSON-serializable simulated observations to the perception role.
3. Pass supplied context and prior proposals through memory and planner roles.
4. Run safety review after the earlier proposal roles so it can inspect their outputs.
5. Run reflection only when a concrete outcome object is supplied; it must not invent an outcome.

Every role returns a strict typed proposal. The normal cognition cycle does not directly execute body actions, approve plans, or treat unreviewed proposals as facts.

## Persistence and audit

Cognition cycles and agent proposal runs are persisted through the database records and migration-backed schema. The audit captures cycle status, bounded context snapshot, role/order, provider and model metadata when available, request ID, duration, usage, proposal payload, review status, and redacted failure information. The entity-scoped audit reader restricts results to the owning life entity.

Proposal review records are persisted separately. The current review and execution services are internal application services; a complete public HTTP review workflow, reviewer-role administration, and database-level tamper-evident audit chain are not yet available.

## Memory retrieval

The retrieval layer supports bounded lexical fallback and optional hybrid ranking when embeddings have been explicitly supplied. OpenAI-compatible and mock embedding providers implement a provider-neutral contract. Indexing is explicit rather than automatically invoked by the normal cognition cycle. External embedding services receive memory text only when the caller explicitly opts into that provider.

The current vector representation is bounded JSON data. It is not a pgvector-backed large-scale index. Lexical retrieval remains the default.

## Invocation and security boundary

The service accepts a SQLAlchemy session, entity ID, objective, optional simulated observations, and optional outcome. Model selection is explicit through the configured model-by-role mapping and ModelRouter.

AI output is untrusted. It must not bypass deterministic validation, ownership checks, autonomy gates, proposal review, or execution safety controls. No unauthenticated public cognition endpoint or real-world actuator is exposed.

## Current limitations

- Agent roles produce proposals; they do not autonomously execute a continuous life loop.
- Persisted audit history does not by itself prove that every configured external model provider is reachable or correctly configured.
- Memory consolidation produces evidence-linked candidates; promotion remains owner-review gated and conservative.
- Semantic retrieval uses bounded JSON vectors rather than pgvector.
- Public reviewer-role administration and HTTP review endpoints remain future work.
- Automated tests exist, but the latest GitHub Actions runs did not allocate runners and therefore did not execute test steps. Runtime verification remains pending.
- No real-world device control is enabled.

## Next implementation stage

Connect verified simulator outcomes to the next cognition cycle through a bounded integration coordinator. Keep each boundary explicit: observation provenance, context snapshot, proposal generation, independent safety review, human approval where required, sandbox execution, and measured outcome feedback. Add end-to-end tests before enabling any longer-running autonomy.

## Deterministic experience feedback

The internal `apply_simulated_experience` rule engine accepts only allowlisted simulator events and requires a stable event ID plus simulation and observation provenance. Fixed, bounded rules update motivational drives; a verified goal-step event may advance only an active goal by at most 0.25 per event. Every event writes an immutable feedback record and a drive revision event in the same transaction. Replayed event IDs are idempotent; reuse with a different payload is rejected.

The normal LLM cognition cycle does not call this service and cannot supply arbitrary drive deltas. The simulator/integration layer must call it only after validating a completed sandbox event. Recent feedback evidence and before/after state are included in the next cognition context. No public event-ingestion route or real-world actuator is exposed.



## Persistent simulation world

The internal `simulation_world` service stores sandbox sessions, typed world objects, bounded observations and allowlisted events. An event is accepted only when every observation ID resolves to a persisted observation in the same simulation and entity. Events are stored before feedback application and exact retries are idempotent. Session transitions are explicit; observations and objects can only be added while the session is running.

The cognition context reads only the latest active simulation for the requested entity, with hard limits on objects, observations and events. This is a persistent world-state/event foundation, not yet a complete 3D environment or physics engine. Public event ingestion and real-world sensor/actuator integration are not exposed.

## Deterministic world stepping

The sandbox supports a deterministic kinematic tick service. Each tick is bounded to at most one second and 100 active objects; objects with an explicit velocity vector are advanced in stable object-ID order. Bounded collision radii are checked pairwise, and overlaps create persisted collision observations plus a tick audit record. This remains a kinematic prototype: it does not provide continuous collision detection or a general multi-body contact solver.

## Articulated body kinematics and MHR frame ingestion

The `body_kinematics` service attaches one validated rig to an active agent object in a running simulation. Rig definitions preserve a single-root acyclic hierarchy, local rest translations, XYZW quaternions and uniform local scale. MHR global skeletons can be converted into local transforms using parent inverse rotation and parent scale. Pose requests are bounded to known joints; requested delta rotations are converted to XYZ Euler angles, clamped against configured per-joint limits, and composed with the rest pose. Forward kinematics persists local and global transform snapshots, propagated uniform scale and limit-hit information.

The `apply_mhr_skeleton_pose` adapter ingests a later global MHR frame for a previously registered MHR rig. It verifies exact joint identity and hierarchy, parent-relative bone offsets and expected global scale; then derives local rotation deltas and root translation before routing the frame through the existing pose validation and persistence path. It is deliberately not a general retargeter: it rejects changed bone offsets and scale rather than guessing how to adapt them. The adapter has regression coverage committed, but the CI runner issue means the test has not yet been executed.

This remains a kinematic foundation. It does not infer semantic joint correspondences across different skeletons, provide inverse kinematics, or connect to physical actuators.

For smooth motion between authored joint keyframes, `interpolate_joint_rotations` performs shortest-arc quaternion SLERP. It requires identical joint-name sets, normalizes inputs, handles antipodal quaternion representations and rejects alpha outside [0, 1]. Interpolated rotations still pass through the same joint-limit and forward-kinematics path before being persisted.

## Muscle activation, multi-joint contributions and joint dynamics

Muscle profiles attach origin and insertion points to named rig joints, define a target joint, torque axis and bounded physical parameters. The sandbox activation step updates activation with a first-order response toward neural excitation, estimates musculotendon path length from persisted global joint transforms and configured via-points, evaluates force-length and bounded force-velocity approximations, applies pennation scaling, and aggregates torque vectors by target joint. Multi-joint contributions are explicit and persisted on each activation frame.

Per-joint dynamics profiles define diagonal rotational inertia, viscous damping, torque saturation and angular-speed limits. The stepper reads the latest revisioned muscle torque proposals, aggregates local-axis contributions, applies torque bounds, integrates angular velocity and angle with a bounded semi-implicit Euler step, and clamps the result to configured joint-angle limits. The resulting state is routed through the same body-pose validation and persistence path. `step_body_control` sequences muscle activation and joint dynamics for one bounded simulation interval using a single transaction boundary.

These are deliberately simplified sandbox approximations. They do not solve full multibody dynamics, tendon compliance, anatomical muscle wrapping/contact, complete muscle coordination, fatigue, reflexes or coupled translational/articulated dynamics. Inertia, damping and muscle parameters must be explicitly configured; no clinical or anatomical defaults are inferred.

## Root translation and ground-contact sensing

Each rig can be assigned an explicit rigid-body mass, collision radius, restitution and friction profile. A bounded sandbox step integrates linear velocity and root position under a configured gravity vector, then resolves contact against a static horizontal ground plane using a sphere proxy, a normal impulse and a bounded tangential friction impulse. Root translation is persisted with the body pose and propagated into joint world transforms. Cognition can receive root position, linear velocity and ground-contact state as proprioceptive context.

This is a single-body translational approximation with a sphere proxy and one static plane. It does not provide body-body collision, angular rigid-body dynamics, articulated contact solving, realistic foot geometry or validated anatomical mass properties. No physical hardware is connected.

## Center of mass and balance perception

A per-rig balance profile explicitly assigns mass and a local center-of-mass offset to selected joints, and names joints that may serve as support points. Evaluation transforms each segment COM through the latest global joint transform, computes the mass-weighted whole-body center of mass, identifies support joints at or below the configured ground-contact tolerance, constructs their convex hull in the horizontal plane, and computes a signed distance margin from the projected COM to the support region. Results record the exact pose revision and are included in cognition context.

This is a static geometric balance estimate. It does not infer body segment masses from anatomy, solve dynamic contact or friction, compute center of pressure, predict falls or guarantee recovery. One or two support points use a configured support radius as a simplified tolerance; three or more points use the convex support polygon.

## Review-gated balance correction and measured feedback

When a balance frame is unstable, the deterministic balance service can project the horizontal center of mass onto the configured support hull and estimate a bounded joint-rotation correction. The proposal records its source pose and balance revisions. A stale balance evaluation is rejected; a stable body produces a no-op result.

An internal reviewer can approve or reject a proposal. A separate explicit execution call accepts only an approved proposal whose source pose and balance revisions still match the latest persisted state. It updates one named rig joint through the joint-limit-aware forward-kinematics path, then immediately persists another static balance evaluation. The before/after stability margins and whether the measured margin improved are recorded.

This is a deterministic heuristic experiment, not a validated whole-body controller. A worse measured result is retained and is not automatically rolled back. The review/apply services remain internal; public reviewer-role administration and a complete authenticated HTTP workflow are not available. No actuator is connected.

## Body perception snapshot for cognition

The read-only cognition context now adds a bounded `digital-life.body-perception.v1` summary for each active rig. It carries the persisted pose revision and timestamp, root position, named global joint transforms, and separate subsystem observations for muscle activation, joint dynamics, balance, and rigid-body state. Each subsystem distinguishes available data from unconfigured or configured-but-unobserved data. Aggregate muscle activation, force, and angular speed are calculated only from persisted observed frames; absent frames are represented as unknown (`null`), never as zero. The perception role is instructed to treat this as a derived sandbox state summary rather than direct biological measurement, preserve provenance and interpretation limits, and avoid unsupported claims. The original detailed state and audit records remain available alongside the summary. This does not add physiological sensors, validated biomechanics, or automatic action authority.

## Bounded body action planning (preview only)

`build_body_action_plan` accepts a structured map of configured muscle names to normalized excitation values, a bounded step count and timestep, and the expected persisted pose revision. It rejects unknown muscles, non-finite values, out-of-range excitation, excessive duration, and malformed identity/revision inputs. The canonical plan is hashed so a later review can be bound to the exact proposal rather than to mutable free text.

`verify_body_action_approval` checks the exact plan hash, current pose revision, and active life/simulation state. It deliberately returns `execution_authorized: false`: this stage creates and validates proposals only. It does not call `step_body_control`, mutate body state, or connect to hardware. A subsequent execution layer must persist an owner/reviewer decision, revalidate ownership and pause/stop state under transaction lock, recheck the source revision, and only then call the sandbox controller. LLM text is not accepted as an actuator command.

## Persisted body action review and sandbox execution

The authenticated body-action API now persists each exact plan and its SHA-256 digest against one life, simulation, rig, and source pose revision. Only the owning account can create, review, inspect, or execute its plans. Review is one-time and records the owner identity, decision, note, and timestamp. Approval does not start execution.

A separate execute request must repeat the approved plan digest. The API locks the life, plan, and simulation rows, rejects PAUSED/STOPPED life state, requires autonomy to remain disabled, revalidates the digest and current pose revision, and then advances the sandbox muscle/joint controller for the bounded number of fixed steps. The body-control service supports a caller-owned transaction so all steps and the final plan status commit together; a failure rolls the batch back. A plan can execute only once. The response records each resulting pose revision and explicitly states that no external actuator is connected.

This remains a low-level, owner-directed muscle-excitation experiment, not an autonomous gait planner or validated human motor controller. The configured muscle and joint profiles must exist, and the physical approximations documented above still apply. No automatic cognition proposal is granted execution authority.


The cognition context also exposes the most recent persisted body action decision and outcome as `digital-life.body-action-feedback.v1`. The perception role can distinguish a pending proposal from an approved or executed one and correlate execution only with its recorded resulting pose revision. This is an audit/proprioception aid, not a reward signal or proof that the intended real-world task succeeded. Unobserved muscle activation and force values remain null rather than being represented as zero.


## Independent body-action safety gate

Every persisted muscle-excitation plan is checked by `digital-life.body-action-safety.v1`, a deterministic gate separate from the language-model safety role. It requires an active life, autonomy disabled, a running simulation, an exact current pose revision, and a balance frame measured at that same revision. The balance estimate must be stable, have at least a 1 cm margin, and contain support contacts. The gate also caps each excitation at 0.35, aggregate excitation at 1.0, total plan duration at 0.25 seconds, and the configured isometric-force upper bound at 1500 N. A failed plan is persisted as `blocked` with its reasons and cannot be reviewed or executed.

The gate is re-run at owner approval and immediately before execution. After every control step, the balance estimator writes a fresh frame in the same database transaction and the gate checks the new pose. Any unstable or insufficiently supported intermediate pose aborts and rolls back the complete multi-step action batch. The safety-agent LLM remains advisory and cannot clear or override this deterministic gate. These thresholds are conservative engineering guards for the current sandbox approximation, not medically validated human safety limits.


The body-control transaction explicitly flushes each new muscle activation frame before joint dynamics reads its torque contribution, then flushes the resulting joint frame and pose before the next substep. This is required because the API session factory disables SQLAlchemy autoflush. Each post-step balance frame is also flushed inside the same transaction so the safety gate can bind its result to the exact new pose revision. The batch still commits only once after every substep passes; any failed check rolls the complete batch back.


## Checkpointed body action lifecycle

A reviewed body action no longer runs all requested substeps in one HTTP transaction. The `execute` endpoint starts the task and advances exactly one bounded simulation step. Each successful step atomically persists its muscle/joint frames, new body pose, fresh balance observation, deterministic safety report, completed-step ordinal, and resulting pose revision. The caller advances subsequent steps through `continue`.

An owner can pause a running action between checkpoints, then resume it only after the original plan digest, latest pose revision, running simulation, active life state, autonomy-disabled interlock, and fresh deterministic safety review all pass again. An owner can cancel a running or paused action; cancellation prevents further steps but does not rewind already committed sandbox motion. A pose change while paused invalidates the checkpoint and marks the action failed. A safety or dynamics failure rolls back the current step and records a failed terminal state while preserving earlier committed checkpoints.

The life-level PAUSE/STOP interlock remains independent: while the life is paused or stopped, no further body action step or resume is accepted. These controls are request-driven checkpoints, not a background real-time scheduler; each request advances at most one simulation step. No hardware actuator is connected.


The checkpoint API surface is:
- `POST /api/v1/life/{entity_id}/body-action-plans/{plan_id}/execute`: starts an approved plan and commits at most one step.
- `POST /api/v1/life/{entity_id}/body-action-plans/{plan_id}/continue`: commits at most one additional step.
- `POST /api/v1/life/{entity_id}/body-action-plans/{plan_id}/pause`: pauses between committed steps.
- `POST /api/v1/life/{entity_id}/body-action-plans/{plan_id}/resume`: revalidates the original approval digest and current checkpoint before returning to running.
- `POST /api/v1/life/{entity_id}/body-action-plans/{plan_id}/cancel`: terminally cancels a running or paused plan without rewinding committed simulation history.

The persisted status set is `pending`, `approved`, `running`, `paused`, `executed`, `rejected`, `blocked`, `cancelled`, and `failed`. The checkpoint ordinal is constrained to the plan's maximum of 20 steps.


## Deterministic cognition proposal safety review

After the planner agent returns its typed proposal, CognitionService runs digital-life.cognition-action-safety.v1 before invoking the safety agent. The report is persisted into the cognition cycle context snapshot, cryptographically bound to the canonical planner-proposal JSON digest, and passed directly to the safety agent, which must explain its evidence and cannot override the deterministic decision. Draft-plan conversion recomputes and verifies that digest so a report cannot be reused for a substituted proposal.

The gate blocks unsupported actions, invalid proposal contracts, inactive life states, and enabled autonomy. Body-motion proposals additionally require an active simulation, an articulated body observation, and a balance observation whose pose revision exactly matches the observed body pose. The balance estimate must be stable and have at least a 1 cm margin. Missing or stale evidence yields needs_more_observation; an observed instability or invalid action yields blocked.

Draft-plan creation requires a persisted cleared_for_owner_review report in addition to separate owner approval of both planner and safety proposals. The report only permits creation of an owner-reviewed draft. It never authorizes execution; downstream plan preflight, explicit owner approval, the independent body-action safety gate, and sandbox execution controls remain mandatory. A stable sandbox balance estimate is not a validated human safety assessment.
