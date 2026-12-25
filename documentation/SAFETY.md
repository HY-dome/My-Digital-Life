# Safety boundaries

1. The initial system is a virtual simulation, not a medical device or real-world robotics controller.
2. Autonomy is disabled by default and cannot be enabled in the current prototype.
3. Every future autonomous action must pass a deterministic validator before execution.
4. PAUSE and STOP must be handled outside model inference and must preempt queued actions.
5. STOP must cancel pending autonomous work, disable autonomy, and leave an auditable event.
6. External device, account, payment, vehicle, or physical-world control is out of scope unless separately designed with explicit permissions and safeguards.
7. Simulated heart rate, fatigue, hydration, and other physiology values are fictional state variables, not measurements.
8. Never commit credentials. Use environment variables and secret managers.


## Global MHR deformation safety gate

The native MHR surface controller is the final enforcement point for all mesh deformation requests.

- `ready`: accepts a single deformation request at a time.
- `paused`: rejects new requests and aborts any in-flight inference. The surface can only reopen through the explicit RESUME command.
- `stopped`: rejects new requests, aborts in-flight inference, hides the surface and remains locked until the explicit RESET flow calls `reset()`.
- `disposed`: aborts outstanding work and permanently rejects initialization or deformation.

A response that arrives after PAUSE or STOP must never be applied to the mesh. The controller checks its current state and its internal abort signal again after inference returns. UI-level disabled controls are supplementary; the controller and each viewport execution entry point enforce the state independently.

The backend accepts PAUSE, RESUME and STOP as synchronous control commands. RESUME is valid only from PAUSED; STOP cannot be resumed and requires RESET. Action execution events are sent back to the life API with a request ID and monotonically increasing revision. The API rejects stale request IDs, out-of-order revisions and invalid lifecycle transitions; duplicate revisions are idempotent. A late cancellation event must never change a STOPPED life back to IDLE.


## API authentication baseline

Every `/api/v1/*` request requires an `Authorization: Bearer <token>` header. The API reads the token only from the server-side `API_AUTH_TOKEN` environment variable and compares it using a constant-time comparison. The token must be at least 32 characters. If it is absent or too short, data API requests fail closed with HTTP 503; missing or invalid credentials receive HTTP 401. The `/health` endpoint remains public for container health checks.

The API also supports bootstrap-authorized user accounts with scrypt password hashes, signed eight-hour access tokens, and owner-scoped life-entity lookups. The browser UI keeps account tokens in memory only. The shared `API_AUTH_TOKEN` remains a privileged deployment-admin credential and registration bootstrap secret; it can access all entities and signs account tokens, so rotating it invalidates active sessions. This is an initial account boundary, not a production identity platform: password reset, email verification, revocation, rate limiting, MFA, and fine-grained roles remain unimplemented. Keep the service localhost/VPN-only and require HTTPS before remote access.


## Individual account and entity isolation baseline

- Accounts are created only with the deployment bootstrap secret `API_AUTH_TOKEN`; public self-service registration is not enabled.
- Passwords are stored using salted scrypt hashes. Passwords are never stored or logged in plaintext.
- Successful login issues an HMAC-SHA256 signed bearer token with an eight-hour lifetime. Its signing key is derived from the server-side `API_AUTH_TOKEN`; rotating that secret invalidates all outstanding account sessions and also changes the bootstrap credential.
- Each life entity created with an account token is assigned to that user. All entity data routes first resolve the life through an owner-scoped lookup; a different account receives 404 for another user's entity.
- The legacy shared `API_AUTH_TOKEN` remains a deployment-admin credential and bypasses per-user ownership checks. Keep it secret and never enter it into normal login; use it only for account creation and trusted administrative operations.
- This is an initial account boundary, not a complete public identity platform. There is no password reset, email verification, login rate limiting, MFA, or fine-grained roles yet. Individual sessions are now stored server-side and can be revoked by logout; bulk administrative revocation and automated cleanup of expired session rows remain pending. Keep the service localhost/VPN-only and use HTTPS before any remote access.


## Memory consolidation review boundary

- Consolidation candidates are unverified suggestions, not facts. They remain separate from recalled memories until explicitly reviewed.
- The current internal review service permits only the account that owns the life entity to approve or reject its candidate. It does not expose an HTTP route.
- Approval revalidates every source ID, entity boundary, episodic type, archive/expiry status, and content fingerprint immediately before promotion.
- Approval creates a long-term semantic memory and a decision record in one database transaction. The promoted memory retains candidate ID, decision ID, reviewer ID, and all source memory IDs.
- Rejection writes a decision record but does not create a memory.
- A candidate can receive only one decision. No AI agent can approve, reject, or promote memory.
- This is an owner-review baseline, not a multi-role moderation system. Public review endpoints, reviewer roles, rate limits, and database-level tamper-evident audit storage remain pending.


The decision log is append-only by application contract: the review service exposes no update or delete operation, and the unique candidate constraint prevents a second decision. Direct database administrators can still modify stored rows; database triggers, cryptographic hash chaining, and external tamper-evident storage are not yet implemented.


### Articulated body safety boundary

- Body rigs are registered only against active agent objects in a running simulation owned by the same life entity.
- Rig hierarchy, joint identity, finite transforms, quaternion normalization, scale bounds, and joint-limit bounds are validated before persistence.
- Pose updates accept only known joint names and store both requested rotations and the clamped result with a monotonically increasing revision.
- MHR skeleton input must declare global space, meters, XYZW quaternions, and multiplicative uniform scale; malformed or cyclic hierarchies are rejected.
- The body kinematics service is an internal sandbox component. It does not expose real-world actuators, and no LLM proposal can directly invoke it.
- Joint limits are configurable kinematic bounds, not clinically validated biomechanical limits. Muscle dynamics, inverse kinematics, balance and contact physics remain unimplemented.


### Muscle actuator boundary

- Muscle profiles are entity- and rig-scoped and can only be configured for a rig in a running owned simulation.
- Excitations are finite values in [0, 1], time steps are limited to 0.25 seconds, and unknown muscle names are rejected.
- Activation frames require a persisted body pose and are stored as revisioned audit records.
- Calculated joint torque vectors are sandbox proposals only; no actuator, robot, or real-world device is connected.
- Parameters are configurable simulation assumptions, not medical or biomechanical prescriptions. The simplified force-length approximation must not be represented as a validated human physiology model.


### Joint dynamics safety boundary

- Joint dynamics must be explicitly configured for each driven joint with bounded positive inertia, bounded damping, torque and angular-speed limits.
- Dynamics steps require a running simulation owned by the same life and a previously persisted body pose; the step interval is capped at 50 ms.
- Muscle torque is saturated by configured per-axis limits and resulting angles are clamped to the rig's joint limits before pose persistence.
- Joint dynamics only update sandbox pose records. They do not command hardware, robotics, avatars outside the sandbox, or real-world actuators.
- The model is not a validated human biomechanical or clinical simulation; do not use its outputs for medical, rehabilitation, or safety-critical decisions.


### Rigid-body physics boundary

- Rigid-body mass, collision radius, restitution and friction must be explicitly configured and are bounded by the service and database constraints.
- Physics steps require a running simulation owned by the same life, a registered rig, a persisted body pose and a timestep no greater than 50 ms.
- Gravity is finite and bounded; ground contact prevents the configured sphere proxy from penetrating the static plane. Normal and friction impulses are computed only within the sandbox.
- This is not a validated anatomical model or full collision engine. It must not be used for medical, rehabilitation, robotics safety, or real-world force predictions.
- No hardware actuator or external physical system is connected.


### Balance-estimation boundary

- Segment masses, local center-of-mass offsets and support joints must be explicitly configured; the system does not invent anatomical mass properties.
- Balance results are static geometric estimates tied to a persisted pose revision. They are not a validated human stability assessment, fall-risk assessment, or clinical measure.
- The support radius is a simplified geometric tolerance; no foot-ground friction cone, center-of-pressure solver, or dynamic contact constraints are implemented.
- The balance evaluator only records state and informs cognition. It does not autonomously command corrective movement or external actuators.


### Balance correction proposal controls

- Corrections are proposals only. The service never changes the body pose or calls an actuator.
- The target joint must exist in the entity-owned rig; gain is limited to `(0, 1]` and maximum angular correction to `(0, 0.35]` radians.
- A proposal requires a balance frame computed from the exact latest pose revision. Stale evaluations are rejected.
- Every proposal records its source pose/balance revisions and starts in `pending` review state. No public review or apply endpoint is available yet.
- This geometric correction heuristic is experimental and must not be used to control a physical robot, human prosthesis, or other hardware.


### Balance correction execution gate

- New corrections begin in `pending` state and require an identified reviewer decision (`approved` or `rejected`).
- Review is invalidated when the source pose or balance frame changes.
- Applying a correction requires a running simulation, entity-scoped proposal lookup, `approved` status, and exact source revision matches.
- A proposal can execute only once. The status, resulting pose revision and execution timestamp are persisted with the pose update.
- Execution changes only the sandbox skeleton pose. It does not call physical hardware, external services, or actuators.
- The correction is a bounded heuristic. Execution triggers a new persisted balance measurement and reports before/after margin and stability; do not assume the correction improved stability.


### Approved balance correction execution boundary

- Only a proposal in `approved` state can be applied, and only once. The service rechecks the source pose and balance revisions before changing the sandbox pose.
- Review and execution are internal service functions, not public API endpoints. A `reviewer_id` string is currently an audit label and is not proof of authenticated identity; do not expose these functions through HTTP until reviewer roles, ownership authorization, rate limiting and append-only decision auditing are implemented.
- Execution affects only the persisted simulation pose. There is no physical actuator connection. The resulting balance is remeasured and stored; a measured improvement is not a guarantee of safe or human-realistic motion.
- The correction heuristic remains experimental and must not control robots, prostheses, or real-world machinery.
