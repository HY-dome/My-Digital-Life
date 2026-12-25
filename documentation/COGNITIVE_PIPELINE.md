# Integrated Cognitive Pipeline

## Purpose

CognitionService connects the existing entity-scoped database context builder to the provider-neutral, proposal-only cognitive agents. It is an internal application service; it is not exposed as an HTTP endpoint while API authentication and usage controls are absent.

## Cycle

1. Build a read-only snapshot for exactly one entity_id: life status and autonomy gate, six motivational signals, active/proposed goals, and relevant non-archived/non-expired memories.
2. Pass bounded, JSON-serializable simulated observations alongside the snapshot to the perception agent.
3. Pass prior proposals and supplied context through memory and planner roles.
4. Run safety review last, so it can inspect all earlier proposals.
5. If and only if a concrete outcome object is supplied, append reflection to assess that supplied outcome. Reflection is not run against an imagined or absent result.

Every role returns a strict typed proposal. The pipeline requires human review and forbids side effects. It does not write memories, update goals or drives, approve plans, or execute body actions.

## Invocation boundary

The service accepts a SQLAlchemy session, entity ID, objective, optional simulated observations, and optional outcome. Model selection remains explicit through the existing model_by_role configuration and ModelRouter.

No unauthenticated public route is added. A future endpoint must first have identity/authentication, per-entity authorization, request budgets, rate limits, and audit logging.

## Current limitations

- Memory selection remains lexical and bounded; embeddings/vector search are not implemented.
- Agent run/proposal records are not yet persisted. The service result is currently returned to its caller only.
- Agent proposals are not automatically converted into persisted plans.
- Human approval and sandbox execution are separate future stages.
- No real-world device control or autonomous operation is enabled.
- Automated tests have been added for the orchestration contract but await a functioning CI runner or controlled local execution.

## Next implementation stage

Add durable agent-run and proposal audit records with migration support, explicit review status, provider/model metadata, request IDs, timing, usage, and failure details. Then add a human-review workflow that can promote an accepted proposal into an approval-gated plan without bypassing the existing execution safety gates.

## Deterministic experience feedback

The internal `apply_simulated_experience` rule engine accepts only allowlisted simulator events and requires a stable event ID plus simulation and observation provenance. Fixed, bounded rules update motivational drives; a verified goal-step event may advance only an active goal by at most 0.25 per event. Every event writes an immutable feedback record and a drive revision event in the same transaction. Replayed event IDs are idempotent; reuse with a different payload is rejected.

The normal LLM cognition cycle does not call this service and cannot supply arbitrary drive deltas. The simulator/integration layer must call it only after validating a completed sandbox event. Recent feedback evidence and before/after state are included in the next cognition context. No HTTP route or real-world actuator is exposed.


## Persistent simulation world

The internal simulation_world service stores sandbox sessions, typed world objects, bounded JSON observations, and allowlisted events. An event is accepted only when every observation ID resolves to a persisted observation in the same simulation and entity. Events are stored before feedback application and exact retries are idempotent. Session transitions are explicit; observations and objects can only be added while the session is running.

The cognition context reads only the latest active simulation for the requested entity, with hard limits of 20 objects, 12 observations, and 12 events. No HTTP endpoint, public event ingestion, real-world sensor, or actuator is exposed. This is a persistent world-state/event foundation, not yet a 3D renderer or physics engine.


## Deterministic world stepping

The sandbox supports a deterministic kinematic tick service. Each tick is bounded to at most one second and 100 active objects; objects with an explicit velocity vector are advanced in stable object-ID order. Bounded collision radii are checked pairwise, and overlaps create persisted collision observations plus a tick audit record. This is a kinematic prototype only: it does not yet model forces, mass, friction, articulated bodies, muscle actuation, or continuous collision detection.


## Articulated body kinematics

The `body_kinematics` service attaches one validated rig to an active agent object in a running simulation. Rig definitions preserve a single-root acyclic hierarchy, local rest translations, XYZW quaternions, and uniform local scale. MHR global skeletons can be converted into local transforms using parent inverse rotation and parent scale. Pose requests are bounded to known joints; requested delta rotations are converted to XYZ Euler angles, clamped against configured per-joint limits, and composed with the rest pose. Forward kinematics produces persisted local and global transform snapshots, including propagated uniform scale and a list of limit hits. Cognition receives only the latest pose for rigs in the active simulation belonging to the requested life entity.

This remains a kinematic foundation. It does not yet provide muscle forces, inverse kinematics, joint torque, balance, contact resolution, skinning/mesh deformation from these stored poses, or physical actuator control. No public pose endpoint is exposed; pose generation remains an internal sandbox service.


For smooth motion between authored joint keyframes, `interpolate_joint_rotations` performs shortest-arc quaternion SLERP. It requires identical joint-name sets, normalizes inputs, handles antipodal quaternion representations, and rejects alpha outside [0, 1]. Interpolated rotations still pass through the same joint-limit and forward-kinematics path before being persisted.


## Muscle activation and torque proposals

Muscle profiles attach an origin and insertion to named rig joints, define a target joint, torque axis and bounded physical parameters. The sandbox activation step updates activation with a first-order response toward neural excitation, estimates musculotendon length from the latest persisted global joint transforms, evaluates a smooth isometric force-length curve around optimal fiber length, applies pennation scaling, and aggregates moment-arm torque vectors by target joint. Each muscle frame is append-only and records excitation, activation, length, normalized fiber length, force and torque. The latest bounded muscle state is made available to the cognition context.

This is a deliberately simplified actuator approximation. It omits Hill-type force-velocity behavior, tendon compliance dynamics, moment-arm variation with joint angle, muscle wrapping, antagonist coordination, fatigue, reflexes, and coupled rigid-body dynamics. Torque is returned as a sandbox proposal and is not integrated into the body pose or sent to an external actuator.


## Muscle-to-joint dynamics loop

Per-joint dynamics profiles explicitly define diagonal rotational inertia, viscous damping, torque saturation and angular-speed limits. The stepper reads the latest revisioned muscle torque proposals, aggregates their local-axis contributions for each target joint, applies torque bounds, integrates angular velocity and angle with a bounded semi-implicit Euler step, and clamps the result to the rig's configured joint-angle limits. The resulting Euler state is converted to a quaternion and sent through the same body-pose validation and persistence path. The cognition context receives the latest joint angles, angular velocities and applied torque as entity-scoped proprioceptive state.

This is a rotational sandbox approximation only. It does not solve full multibody dynamics, translation, contacts, friction, balance, collisions between body parts, tendon velocity effects, or muscle coordination. Inertia and damping must be explicitly configured; no clinical or anatomical defaults are inferred. It is not connected to physical actuators.


`step_body_control` sequences the muscle activation update and joint dynamics step for a single bounded simulation interval. It returns both muscle force/torque estimates and the new joint/body pose revisions. The call is still a sandbox-only internal service and does not grant an AI agent direct execution authority.


## Root translation and ground-contact sensing

Each rig can be assigned an explicit rigid-body mass, collision radius, restitution and friction profile. A bounded sandbox step integrates linear velocity and root position under a configured gravity vector, then resolves contact against a static horizontal ground plane by clamping the sphere proxy against penetration, calculating a normal impulse, and limiting tangential friction impulse. The root translation is persisted with the body pose and applied to every joint's world-space transform. Cognition receives the resulting root position, linear velocity and ground-contact state as proprioceptive context.

This is a single-body translational approximation with a sphere proxy and one static plane. It does not provide body-body collision, angular rigid-body dynamics, articulated contact solving, realistic foot geometry, center-of-mass estimation, or validated anatomical mass properties. World gravity defaults to `[0, -9.81, 0]`; `gravity_xyz_m_s2` and `ground_plane_y_m` can be explicitly supplied in simulation world state. No physical hardware is connected.


## Center of mass and balance perception

A per-rig balance profile explicitly assigns mass and a local center-of-mass offset to selected joints, and names the joints that may serve as support points. Evaluation transforms each segment COM through the latest global joint transform, computes the mass-weighted whole-body center of mass, identifies support joints at or below the configured ground-contact tolerance, constructs their convex hull in the horizontal plane, and computes a signed distance margin from the projected COM to the support region. The append-only result records the exact pose revision used and is included in cognition context.

This is a static geometric balance estimate. It does not infer body segment masses from anatomy, solve dynamic contact or friction, compute center of pressure, predict falls, or generate corrective actions. One or two support points use a configured support radius as a simplified tolerance; three or more points use the convex support polygon.


## Review-gated balance correction proposals

When a balance frame is unstable, the deterministic balance service can project the horizontal center of mass onto the configured support hull and estimate a bounded joint-rotation correction. The caller must name a valid rig joint and provide a gain and maximum angle within strict limits. The proposal records the source pose and balance revisions and is visible in cognition context. A proposal is refused if the balance evaluation is stale; a stable body produces a no-op result.

This is a kinematic suggestion, not a validated controller or guarantee of recovery. The selected control joint and segment mass/COM configuration are supplied explicitly. Proposals remain pending and do not change the body pose, approve themselves, or call actuators. Applying a proposal requires a separate authenticated human-review workflow and a fresh-state check, which are not yet exposed as an HTTP endpoint.


## Human-reviewed balance correction cycle

The balance controller can generate a bounded, review-only joint rotation proposal from a fresh balance frame. A reviewer can approve or reject it; review does not change the body pose. A separate explicit execution call accepts only an approved proposal whose source pose and balance revisions still match the latest persisted state. It composes the correction with the current joint rotation and routes the result through the existing joint-limit-aware forward-kinematics path. The resulting pose revision and execution timestamp are stored on the proposal record and surfaced to cognition.

This is a deterministic heuristic proposal, not a validated whole-body controller. The selected control joint and segment mass/COM/support parameters are configured inputs. After the pose update, the service immediately runs and persists another static balance evaluation, returning the before/after stability margins and whether the measured margin improved. This is measurement, not a guarantee of recovery; a worse result remains visible and is not automatically rolled back. No physical actuator is connected.


## Human-reviewed correction and measured feedback

An unstable balance proposal can be reviewed internally as approved or rejected. Review records the reviewer label, decision and optional note without changing the pose. An approved proposal can then be explicitly applied to the sandbox pose, but only if the original pose and balance revisions are still current. The execution operation updates one named rig joint, records the resulting pose revision and immediately remeasures the body's geometric balance.

The measured post-execution stability margin, stable flag and improvement result are persisted against the proposal and exposed to cognition. The outcome reader is idempotent and reuses the fresh measurement produced by execution. This creates a first feedback loop: propose → review → sandbox apply → remeasure → record outcome. It does not autonomously retry, select another joint, or control hardware. Review/apply functions remain internal; no public HTTP endpoint or authenticated reviewer-role workflow exists yet.
