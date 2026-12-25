# MHR runtime service

Status: isolated service implemented; MHR runtime image build, Compose validation, service startup and Web/API smoke checks pass in CI. **Actual licensed model assets are not installed in this repository, so real MHR inference and visual fidelity remain unverified.**

## Why this is isolated

The main API remains on Python 3.11. The MHR worker uses Python 3.12 and the pinned `mhr==1.2.2` package with CPU-only PyTorch. It is an optional Compose profile and does not change the main API's dependencies or life-control policy.

Upstream references:
- MHR source and model overview: https://github.com/facebookresearch/MHR
- MHR Web Viewer API and coordinate handling: https://github.com/facebookresearch/MHR/blob/main/web-viewer/README.md
- Pinned package release: https://pypi.org/project/mhr/1.2.2/

The MHR repository's code is Apache-2.0. That does not automatically grant redistribution rights for model assets. Review the asset terms before downloading or sharing them.

## Prepare model assets

Use Python 3.12 or later on the host:

```bash
python -m pip install mhr==1.2.2
```

Download the official converted LOD 1 assets into a local-only directory:

```bash
MHR_ASSETS_DEST=./runtime-assets/mhr mhr-download-assets --lod 1
```

On PowerShell:

```powershell
$env:MHR_ASSETS_DEST = ".\runtime-assets\mhr"
mhr-download-assets --lod 1
Remove-Item Env:MHR_ASSETS_DEST
```

The expected mounted directory is `runtime-assets/mhr/assets`. It is ignored by Git and mounted read-only into the container. Do not commit model weights or downloaded assets.

## Build and start the optional worker

```bash
docker compose --profile mhr build mhr-runtime
docker compose --profile mhr up -d mhr-runtime
```

The service is published only on host loopback:

- Health: http://127.0.0.1:8892/health
- Metadata: http://127.0.0.1:8892/api/v1/metadata

The health response reports `ready` only when model loading succeeded. Without assets, the process can start but its health check remains unhealthy and inference returns HTTP 503. This is intentional and prevents an empty service from appearing operational.

## Deformation request

`POST /api/v1/deform` accepts three finite arrays:

- `identity_coeffs`: exactly 45 values
- `model_parameters`: exactly 204 values
- `face_expr_coeffs`: exactly 72 values

The worker evaluates one character at a time under a process-local inference lock. It returns the vertex buffer as base64-encoded little-endian float32 XYZ values in meters. It rejects malformed dimensions and non-finite output. The endpoint also returns the MHR global skeleton state: per-joint names, parent indices, global positions in meters, normalized XYZW quaternions, and uniform scale. This is global rig state, not local glTF bone transforms; retargeting into an unrelated GLB skeleton still requires an explicit rest-pose and coordinate-system mapping. The endpoint does not generate animation clips, stream updates, select GPUs, or schedule multiple characters.

## Network and safety boundary

- The worker is an optional Compose profile.
- Host publishing is bound to `127.0.0.1:8892`, not all interfaces.
- Model files are mounted read-only.
- No autonomous action or real-world device control is implemented here.
- This worker is a geometry inference component only. The main simulation API remains the authority for lifecycle and PAUSE/STOP policy.
- Do not expose this endpoint publicly. Authentication, API-proxy integration, request rate limits and browser streaming must be implemented before remote deployment.

## Verification still required

1. Build the image on the target machine and download the reviewed assets.
2. Confirm `/health` reports `ready`.
3. Compare a neutral inference with the official MHR viewer.
4. Verify vertex count, finite values, coordinate scale and orientation.
5. Exercise parameter changes and compare expression/pose deformation.
6. Verify skeleton joint count, parent hierarchy, quaternion orientation, and scale against the official viewer before using the data to drive a browser skeleton.\n7. Install the reviewed assets locally, compare actual browser rendering with the official MHR viewer, and verify coordinate orientation and facial/pose deformation. The native topology BufferGeometry adapter is implemented; GLTF retargeting remains separately gated by a reviewed mapping.

## Browser vertex-buffer integration

The web client includes `apps/web/src/mhr-vertex-buffer.ts`, a validated decoder for the runtime's little-endian float32 XYZ payload. It updates an existing Three.js position attribute in place and refreshes geometry bounds. The helper intentionally requires a pre-existing position attribute with the exact vertex count: this is a guardrail, not proof that two meshes share topology or vertex ordering. Do not apply MHR vertices to an arbitrary GLB mesh based on vertex count alone. A compatible MHR topology/index buffer or an explicit verified vertex correspondence is required before rendering the deformed surface. Unit tests live in `apps/web/src/mhr-vertex-buffer.test.ts`.

## Global-to-local skeleton transform utility

The web client also includes `apps/web/src/mhr-skeleton-transforms.ts`. It validates the MHR global skeleton metadata, unique joint identities, parent indices, single-root hierarchy, cycles, finite positions, non-zero quaternions and positive uniform scales. It derives each non-root joint's parent-relative translation, quaternion and scale while preserving MHR's coordinate basis. Tests cover parent rotation, parent scale, non-topologically ordered parent indices and malformed hierarchies.

This is a hierarchy conversion only. It is **not** a retargeter for an arbitrary GLB: target bone rest transforms, joint-name correspondence, axis conversion and translation scaling must still be supplied and validated before driving a different rig. Do not feed these transforms directly into `GltfHumanModelAdapter.setPose` unless the target GLB is proven to share the same skeleton rest pose and coordinate basis.


## Explicit GLB rig retargeting utility

The web client includes `apps/web/src/rig-retargeter.ts`, a pure local-transform retargeting engine. It requires three explicit skeleton descriptions (source rest, source current, and target rest), a source-to-target joint map, a declared source-to-target basis quaternion, and a per-joint translation policy. Rotation is transferred as a source rest-relative delta applied to the target rest rotation. Translation is transferred only when explicitly enabled, using the source local displacement, declared basis, and explicit scale factor. Unmapped target joints remain at target rest pose.

The engine rejects duplicate/unknown mappings, non-one-to-one mappings, invalid transforms, cycles, and mapped parent-hierarchy mismatches. It does not infer joint correspondence, estimate rest pose, retarget skinned mesh vertices, or automatically configure the current `human.glb`. The repository does not yet contain a verified target GLB rest-pose manifest or a validated MHR-to-target joint map, so this utility is not wired into the viewport and must not be treated as live character driving. Tests cover identity/rest preservation, rotation deltas, basis conversion, translation scaling, and invalid mapping cases.

## Loaded GLB rig inspection

The web client now includes `apps/web/src/three-rig-inspector.ts` with two distinct paths. `inspectThreeRig()` captures the currently evaluated local bone transforms for diagnostics. `inspectThreeRigBindPose(modelRoot, skeleton)` reads the supplied Three.js `Skeleton.boneInverses`, inverts them to recover the stored bind-world matrices, and converts those matrices into parent-relative rest transforms compatible with the retargeter. The top-level bone is expressed relative to the model root; child bones are expressed relative to their nearest ancestor bone.

Use the bind-pose path for retargeter rest data, not the current-pose inspector. The caller must choose the exact `Skeleton` associated with the target skinned mesh; a scene may contain multiple independently bound skeletons. Both paths reject duplicate/empty bone names and invalid transforms. Tests cover hierarchy extraction, intermediary nodes, current versus stored bind pose, root transforms, and invalid skeleton metadata. This still does not infer MHR-to-GLB joint mappings or activate retargeting in the viewport.

## Review-only joint mapping suggestions

The web client includes `apps/web/src/joint-mapping-suggestions.ts`. It compares normalized bone names, known naming aliases, and laterality markers to produce ranked candidate pairs for a human to review. Exact normalized names are marked high-confidence; known aliases are review-only; weak token matches are explicitly marked weak. Left/right mismatches are excluded.

These suggestions are not anatomical proof and are not automatically converted into `RigJointMapping` entries. In particular, common labels such as `arm`, `spine`, or `root` can refer to different anatomical levels across rigs. A reviewer must verify the actual bones, hierarchy, rest orientation, and segment lengths before authoring an explicit mapping. The suggestion utility is intentionally separate from `buildRetargetPose` and does not enable viewport retargeting. Tests cover normalization, aliases, laterality, ambiguous candidates, custom aliases, and invalid names.

## Rig structure and proportion analysis

The web client includes `apps/web/src/rig-structure-analysis.ts`. Given an explicit list of source/target joint pairs, it checks whether each mapped parent has the corresponding mapped target parent, reports unmapped joints, and measures each non-root joint's local parent-to-child segment length. Segment ratios outside the configurable default range (target/source 0.25–4.0), zero-length segments, or hierarchy mismatches make the report incompatible. The module also reports angular differences between local rest-pose quaternions.

These are diagnostics, not proof of anatomical equivalence. Local segment length is measured from the supplied parent-relative position and does not include a reconstructed world-space scale chain. Ratios must not be copied blindly into translation-scale settings. A rig can have compatible topology and still differ in joint axes, roll, proportions, skin weights, or deformation behavior. Tests cover hierarchy mismatches, unmapped joints, length ratios, zero-length segments, malformed skeletons, and quaternion angular differences.

## Coordinate-basis calibration

The browser client now includes `apps/web/src/coordinate-basis-calibration.ts`. It accepts source and target 3×3 coordinate-basis matrices in row-major order, where each matrix describes its axes in a shared reference frame. It validates finite values, orthonormal rows, and a right-handed determinant of +1, then computes the proper source-to-target rotation as `targetBasisᵀ × sourceBasis`. The result includes an XYZW quaternion suitable for the existing retargeter's `sourceToTargetBasis` field, the corresponding matrix, and an angular correction diagnostic. A vector conversion helper uses that quaternion.

Left-handed bases and reflections are intentionally rejected: a quaternion represents a proper rotation, not a reflection. If the source and target coordinate systems differ in handedness, that must be resolved by an explicit geometry/axis conversion stage rather than silently forced into quaternion conjugation. This module does not infer axis conventions from GLB metadata and does not calibrate anatomical joint roll. The matrices must be measured or declared from trusted asset metadata. Tests cover identity, a 90-degree axis rotation, non-orthogonal matrices, reflections, non-finite input, and invalid vectors.

## Reviewed rig calibration pipeline

`apps/web/src/rig-calibration-pipeline.ts` joins the existing structure audit and rest-rotation comparison into a reviewable calibration report. It evaluates only caller-supplied approved source/target pairs; name-based suggestions are never promoted automatically. The report includes hierarchy and local segment-length checks plus each mapped pair's rest-rotation angular difference.

`createApprovedRetargetConfig()` produces a runtime retarget configuration only when the approved structure passes its configured checks. It requires a valid coordinate-basis calibration and an explicit translation policy for every approved source joint. Translation scales are never inferred from bone-length ratios, and translation remains opt-in. The configuration retains the supplied rest/current skeletons and explicit pair list; callers can then pass it to the existing pose builder. Rest-rotation differences are diagnostics rather than a rejection threshold because the retargeter preserves the target rest orientation and applies source animation deltas in the calibrated basis.

This is a software calibration pipeline, not an automatic anatomical rig solver. It does not establish that two joints are anatomically equivalent, repair topology, infer mirrored/reflected coordinate systems, or validate final skin deformation. Human review and a real licensed target asset remain required.

## Applying retargeted poses to a loaded GLTF human

`apps/web/src/rig-retarget-adapter.ts` connects the explicit rig retargeter to the existing `HumanModelAdapter`. `applyRetargetedRigPose()` builds the target local transforms from source rest/current and target rest skeletons, wraps them in the adapter's meter-based right-handed +Y pose snapshot, and calls `setPose()`. The GLTF adapter performs the existing model-scale conversion and reports target joint names that are not present as Three.js bones. This is the first direct code path from an approved retarget configuration into a loaded GLTF rig.

The integration does not make the viewport infer a source skeleton, select mappings, or run MHR inference automatically. Callers must supply validated skeleton snapshots, an approved mapping, and a coordinate calibration. It also does not guarantee visually correct skin deformation: a real target GLB with matching bone names, skin weights, bind pose, and verified axis conventions is still required. The integration tests use synthetic Three.js bones to verify the data path and unit conversion; they are not a substitute for testing a licensed production human asset.


## Timestamped pose buffering and interpolation

The browser client includes `apps/web/src/timestamped-rig-pose-buffer.ts`, a bounded buffer for timestamped local-rig frames. Frames must retain the same joint names and parent indices in the same order. Accepted frames are cloned so a producer cannot mutate buffered data after submission. Duplicate timestamps replace the newest frame; older out-of-order frames are rejected; capacity is bounded (default 12 frames).

`sample(timestampMs)` interpolates local positions and positive scales linearly and rotations with quaternion slerp. It returns the two source timestamps and interpolation fraction for diagnostics. It returns null when fewer than two frames exist, when the requested time would require extrapolation, or when the bracketing frames exceed the configured maximum gap (default 250 ms). Invalid transforms, duplicate names, multiple roots, and cyclic or malformed hierarchies are rejected before buffering.

This module is deliberately transport-agnostic. It does not open a WebSocket, create an MHR inference stream, estimate clock offset, or schedule rendering. The caller must provide timestamped frames on a consistent clock, sample at the desired render time, assign the sampled skeleton to the approved retarget configuration's `sourceCurrent`, and then call `applyRetargetedRigPose()`. This keeps missing-frame behavior explicit rather than inventing motion or extrapolating stale poses. Unit tests cover interpolation, duplicate/out-of-order timestamps, capacity, large gaps, topology changes, invalid transforms, and input immutability.


The retarget adapter also exposes `applyBufferedRetargetedRigPose()`. It samples the buffer at the caller's render timestamp and supplies that interpolated source skeleton as `sourceCurrent` to the approved retarget configuration. If no safe sample exists, it returns `null` and leaves the model untouched; it does not replay the last pose or extrapolate. The caller remains responsible for feeding frames and choosing a render timestamp on the same clock as the frame timestamps.


## Deterministic rig pose playback controls

`apps/web/src/rig-pose-playback-controller.ts` adds a caller-clock-driven playback state machine around `TimestampedRigPoseBuffer`. It exposes `stopped`, `playing`, and `paused` states, a configurable presentation delay (0–2000 ms), and explicit `play()`, `pause()`, `stop()`, and `reset()` operations. Playback cannot start without buffered frames. Sampling subtracts the presentation delay from the caller's clock and preserves the buffer's no-extrapolation / maximum-gap rules.

PAUSE holds the last successfully sampled pose and returns an independent clone; it does not advance the presented pose as the caller's clock moves. STOP and RESET clear buffered frames and the held sample, so a stale pose cannot be replayed after stopping. A stopped controller may accept new frames for preloading, but playback must be started explicitly again. `applyPlaybackRetargetedRigPose()` connects this controller to the approved retarget adapter; null samples leave the model untouched. The controller does not own a transport, wall clock, render loop, or network connection, and is not yet wired into `HumanViewport`. The application must call it from its own render/update loop using the same timestamp domain as incoming frames.

Tests cover startup gating, presentation delay, pause hold, stop clearing, sample immutability, and invalid clock/delay values. These deterministic controls are not evidence of a live MHR stream or autonomous motion.


The playback-to-adapter path is covered by an additional integration test in `apps/web/src/rig-retarget-adapter.test.ts`: a synthetic GLTF pelvis receives an interpolated source pose, retains the same pose while playback is paused, and is not mutated by subsequent STOP samples. This validates the controller/retarget/adapter boundary only. `HumanViewport` still uses its GLTF animation-clip controls and does not yet accept a live playback controller or source-rig stream. A future viewport integration must apply retargeted poses after `AnimationMixer.update()` in each render tick so clip evaluation cannot overwrite the incoming rig pose; it must also define explicit ownership when clip animation and retargeted pose input are both enabled.

## Validated MHR rig-frame ingestion gate

The browser client includes `apps/web/src/mhr-rig-frame-ingestor.ts`. It accepts an explicit frame envelope containing a non-negative safe-integer sequence, a finite timestamp, and the MHR global skeleton contract. It converts the global skeleton to parent-relative local transforms with `mhrGlobalSkeletonToLocal()`, expands the uniform local scale into the three-axis `RigSkeleton` scale, and submits the result to the bounded timestamped buffer.

The gate starts in `stopped`; callers must explicitly call `start()` before frames are accepted. `pause()` blocks further ingestion without clearing buffered frames. `stop()` blocks ingestion, clears the pose buffer, and resets the sequence baseline; a subsequent `start()` is required before accepting new frames. Duplicate or decreasing sequence numbers are rejected. A malformed frame does not consume its sequence number. Read-only metrics expose accepted/rejected counts, the last accepted sequence, and current buffer size.

This is an ingestion and safety boundary only. It does not open a socket, poll the MHR HTTP endpoint, reconnect, synchronize clocks, or infer missing frames. A transport adapter must supply monotonically increasing sequence numbers and timestamps in the same clock domain used by playback. STOP must also stop the upstream producer or abort its request loop; this class prevents late frames from entering the cleared buffer but cannot cancel a network connection it does not own. Unit tests cover lifecycle gating, sequence rejection, global-to-local conversion, malformed frames, and stop/restart behavior.

## Browser one-shot inference client

The web client now includes `apps/web/src/mhr-deform-client.ts`. `MhrDeformClient.deform()` validates the exact 45/204/72 finite coefficient dimensions, sends one `POST /api/v1/deform`, checks the returned vertex metadata and validates the global skeleton before returning it. It supports caller-provided `AbortSignal` and a bounded request timeout (30 seconds by default). HTTP errors are surfaced; there is no automatic retry, polling, or reconnect loop.

`requestAndIngest()` optionally passes the checked skeleton to the explicit `MhrRigFrameIngestor` lifecycle using a caller-supplied timestamp. The timestamp must use the same monotonic clock domain as the playback/render loop (for example, `performance.now()`); do not mix it with wall-clock timestamps. Sequence numbers are generated monotonically by the client and advance only after the ingestor accepts a frame. The method returns the vertex payload separately; it does not attach vertices to a GLB mesh.

The default endpoint is `http://127.0.0.1:8892/api/v1/deform`. Browser cross-origin access is restricted by the MHR service's `MHR_CORS_ORIGINS` allowlist. Compose defaults include localhost development origins on ports 5173 and 8080. For a different deployment origin, set `MHR_CORS_ORIGINS` in the environment to a comma-separated list of exact trusted origins before starting the optional MHR profile. Do not use wildcard origins or expose the unauthenticated inference service to the public internet.

Tests cover request dimensions, response skeleton validation, HTTP failures, caller cancellation, and the explicit ingestor start requirement. They use a mocked HTTP response; they do not prove that licensed MHR weights are installed or that real inference succeeds.


## Explicit MHR-to-GLTF runtime controller

`apps/web/src/mhr-rig-runtime-controller.ts` adds a caller-driven orchestration boundary across the one-shot HTTP client, frame ingestor, timestamped playback controller, approved retarget configuration, and a loaded `HumanModelAdapter`. The constructor requires all dependencies, requires ingestion and playback to share the same buffer, and rejects an empty joint-mapping list. It does not infer anatomical correspondence or construct calibration data.

The controller exposes explicit `start()`, `requestFrame()`, `play()`, `pause()`, `apply()`, and `stop()` methods. `requestFrame()` performs one HTTP inference only; it does not schedule repeated requests. Concurrent requests are rejected. PAUSE aborts an in-flight request and holds the last sampled pose. STOP aborts in-flight work, stops playback, clears buffered poses, and requires an explicit restart. Lifecycle generations prevent a request completing across a pause/stop boundary from being reported as a current accepted frame.

The application owns request cadence, coefficient generation, timestamps, render scheduling, model loading, and the reviewed source/target rest-pose calibration. Call `apply(timestampMs)` after `HumanModelAdapter.update(deltaSeconds)` in the render tick when both clip animation and retarget input are intentionally coordinated; otherwise disable competing clip animation while retarget playback is active. No MHR vertex payload is applied to the GLB mesh because matching vertex topology and ordering have not been established.

The controller is not yet wired into `HumanViewport` and does not imply that a real MHR model or GLB asset is present. Unit tests use mocked inference responses and a synthetic one-joint rig to validate lifecycle and adapter boundaries only.


## HumanViewport runtime bridge

The browser viewport accepts an optional `createRuntimeController(adapter)` factory and
an `onRuntimeControllerReady(controller)` callback. The factory runs only after a GLTF
model has loaded and its `GltfHumanModelAdapter` has been created. A caller can use the
callback to retain the controller and explicitly call `start()`, supply MHR coefficient
requests, and request individual frames; the viewport never starts inference itself.

Each render tick advances the GLTF animation mixer first and then calls the runtime
controller's `apply(performance.now())`. Incoming MHR frame timestamps must therefore
use the browser `performance.now()` clock domain. The bridge is nullable and preserves
the ordinary GLTF-only render path when no controller is supplied.

The viewport owns a controller returned by its factory: it calls `stop()` on unmount or
when the model viewport is recreated, aborting in-flight work and clearing buffered poses.
The callback receives `null` during cleanup. The runtime remains opt-in; no coefficient
source, automatic request loop, GLB/MHR vertex correspondence, reviewed joint mapping,
or production model weights are supplied by this bridge. Callers must construct the
controller with a validated, reviewed retarget configuration and valid MHR inputs.


## GLTF skinned-rig bind-pose preflight

`apps/web/src/human-rig-preflight.ts` inspects every `SkinnedMesh` independently and
reports its mesh name, bound skeleton joint count, and whether its stored bind pose can
be reconstructed with `inspectThreeRigBindPose()`. A scene with multiple skinned meshes
therefore exposes separate candidate skeletons instead of silently selecting one.
The viewport displays these per-mesh diagnostics alongside the general bone inventory.

The preflight is diagnostic only. It does not decide which mesh is the intended body,
infer anatomical correspondence, approve joint pairs, calibrate coordinate bases, or
create a runtime controller. A valid bind pose means the stored Three.js skeleton
metadata is structurally readable; it does not prove that the rig is anatomically
suitable or compatible with MHR. Tests use synthetic Three.js rigs and do not replace
inspection of the actual production GLB.


Viewport safety-command propagation: `PAUSE` now pauses both the GLTF animation mixer
and the injected MHR runtime controller (aborting any in-flight one-shot request while
retaining its buffered pose according to controller semantics). `STOP` stops the mixer
and stops the MHR controller, aborting in-flight work and clearing buffered poses. A
subsequent runtime start remains an explicit caller action; the viewport does not
automatically restart inference when another visual action is selected.


## Native MHR triangle topology

The runtime exposes `GET /api/v1/topology` for the exact native LOD 1 triangle index buffer. The response includes vertex, triangle and index counts plus Base64 little-endian uint32 indices. At model load, the service validates that the topology is a non-empty Nx3 integer array and that every index falls within the model's vertex range.

This is intentionally separate from `POST /api/v1/deform`: the topology is invariant for a fixed model/LOD, while each deformation request returns new vertex positions. The browser can therefore create one persistent indexed `THREE.BufferGeometry`, set its index once, and update only its position attribute for later frames.

**Rendering rule:** MHR's forward pass returns the evaluated/deformed surface. Pair those positions with the matching native MHR topology and render as a standalone mesh. Do not attach the same already-deformed positions to an unrelated GLTF `SkinnedMesh` and apply the MHR pose again; that risks double deformation. A separate GLTF retargeting path remains possible, but it requires its own reviewed skeleton mapping and should not also consume the already-posed MHR surface as if it were a neutral bind-pose mesh.

The topology route is covered at the engine-contract level by deterministic fake-model tests. A real-asset integration test and browser rendering check remain pending until the licensed MHR assets are installed.


## Browser-native topology adapter

The web client includes `apps/web/src/mhr-topology.ts`. `MhrTopologyClient` fetches the fixed topology once, validates the encoded uint32 index buffer and all index bounds, then creates a standalone indexed `THREE.BufferGeometry` with a correctly sized position attribute. The geometry can be retained while subsequent `/api/v1/deform` responses update its position attribute through `updateMhrVertexPositionsFromResponse()`.

This adapter deliberately does not attach a skeleton or create a GLTF `SkinnedMesh`: MHR's deformation response is already evaluated geometry. It also does not start a request loop or create a material, scene object, or character controller. Those remain explicit viewport/application responsibilities. Tests cover index decoding, invalid indices, configured resource ceilings, endpoint failures and persistent geometry construction.


## Browser viewport integration

The main React application mounts `apps/web/src/MhrNativeViewport.tsx`. It creates the Three.js scene, camera, lighting and orbit controls; loads the native MHR topology; performs one neutral inference request; and displays the returned evaluated vertices. `VITE_MHR_API_URL` may override the default local service base URL. The viewport exposes a retry action when the runtime is not ready.

The viewport is not yet a real-time animated character. It intentionally does not invent pose-to-action mappings or issue background inference requests. The existing GLTF viewer remains a separate workflow for licensed third-party meshes and explicitly reviewed retarget configurations.


## Facial expression metadata endpoint

`GET /api/v1/metadata` returns MHR v1.x coefficient dimensions and the official 72 semantic facial expression names from `mhr.FACE_EXPRESSION_NAMES`. The facial expression UI uses the upstream viewer's documented [-1, 1] coefficient range and submits one selected expression per explicit inference request. This route does not require model weight files, but it does require the MHR Python package to be installed.


## Asset-derived pose parameter metadata and controls

When the model assets are loaded, `GET /api/v1/metadata` now returns all 204 official pose parameter names, each parameter's explicit MHR minimum/maximum when one exists, an anatomical category, and the joints influenced by that parameter. Parameters without an explicit finite MHR min/max are marked unbounded and cannot be edited in the current slider UI; no generic fallback range is invented. These values are read from the pinned MHR model's `character_torch.parameter_transform`, `parameter_limits`, and 127-joint skeleton. The anatomical categories follow the official MHR Web Viewer naming convention. No 204-dimensional names or ranges are hardcoded.

Without model assets, the endpoint still returns the package-provided 72 face-expression names and coefficient dimensions, but marks `pose_metadata_available=false` and returns an empty pose list. This keeps the expression metadata available without pretending that the rig parameterization can be inspected without the model assets.

The browser exposes a one-parameter-at-a-time pose editor when the full metadata is available. The user selects one named parameter, adjusts it within the asset-derived limits, and explicitly applies one inference. Previously applied pose and facial-expression coefficients are preserved when changing the other control group. This is a low-level parameter editor, not a semantic WALK/SIT/WAVE action system; action presets, temporal interpolation and continuous frame scheduling remain future work.

The 204 model inputs are not treated as 204 independently named joint Euler angles. MHR maps the input vector through its official parameter-transform matrix into the rig's local joint parameter representation. Parameter-to-joint influence metadata is derived from that matrix and is informational; it does not itself constitute a natural-language action mapping.


The browser also exposes all 45 identity/body-shape blendshape coefficients using the official [-3, 3] range. These are latent coefficients, not direct anthropometric measurements. Identity, pose and expression values are preserved across their respective one-shot Apply operations.


## Validated MHR motion timeline foundation

The browser now includes `apps/web/src/mhr-motion-timeline.ts`, a pure, testable keyframe layer for complete MHR coefficient frames. A clip stores all 45 identity coefficients, 204 pose parameters and 72 facial-expression coefficients at each strictly increasing timestamp. The first keyframe must be at time zero; clip duration and keyframe count are bounded.

Validation uses the active metadata supplied by the caller. Identity and facial-expression values are checked against their documented coefficient ranges. When the 204 pose-parameter metadata is supplied, each bounded value must remain inside its explicit MHR min/max; unbounded parameters must remain zero and cannot be animated. The sampler uses linear interpolation and clamps to the clip endpoints.

`MhrMotionPlaybackController` provides an injected-clock/scheduler playback state machine. It allows only one inference callback at a time; while inference is pending, elapsed time advances and intermediate samples are dropped rather than queued. Pause and stop abort the active callback signal while retaining the in-flight guard until the request settles, preventing a rapid restart from overlapping the same surface request. The native viewport now provides a manual keyframe capture panel with duration, capture-time, PLAY, PAUSE and STOP controls. It captures the current identity, pose and expression vectors, validates the complete clip against active MHR metadata, and applies interpolated samples through the persistent native surface. No semantic WALK/SIT/STAND/WAVE clips or natural-motion mappings are included. Real motion quality still requires installed model assets and reviewed, source-grounded keyframes.



### Motion clip keyframe management and JSON interchange

The native viewport now displays captured keyframes in timestamp order, supports selecting a keyframe and deleting selected non-zero keyframes, and preserves the required time-zero start frame. Motion clips can be exported as inert JSON using the versioned `mhr-motion-clip/v1` schema. The document records the MHR model family and exact 45/204/72 coefficient dimensions; it contains no model weights, mesh assets or executable content.

JSON import is limited to 8 MiB and is parsed as data only. The importer rejects unsupported schema versions, mismatched MHR model-family/dimension metadata, malformed or non-finite coefficient vectors, invalid timestamps, oversized clips and values outside the active runtime's identity, expression and explicit pose ranges. Unbounded pose parameters must remain zero. Imported clips replace the current timeline only after the entire document passes validation. The UI supports clips up to the timeline's 10-minute safety ceiling; imported data is never treated as trusted merely because it was previously exported by this application.


The document also records the active identity coefficient range and the ordered 204 pose-parameter names. Import requires an exact match for the MHR family, dimensions, identity range and pose-name mapping, in addition to validating all coefficient values against active limits. This prevents applying a clip to a different parameter ordering even when its dimensions happen to match. Timeline editing and playback controls are locked while an import is being read and validated.


The portable motion document also fingerprints the ordered 72 official facial expression names. This prevents a clip from silently applying expression coefficients to a changed semantic ordering even when the expression vector still has 72 values. The runtime metadata endpoint exposes the MHR family identifier even when model assets are not loaded; actual pose mapping checks still require the loaded asset-derived metadata.


## Asset-derived pose-parameter to joint-transform channel map

The loaded MHR asset's official parameter-transform matrix is now exposed at finer granularity by `GET /api/v1/metadata`. Each of the 204 pose parameters retains its affected-joint list and additionally reports the exact non-zero transform channels and coefficients for each affected joint. The channel names are `translation_x/y/z` and `rotation_x/y/z/w`, matching the seven-value per-joint parameter-transform layout in the MHR runtime.

These are raw coefficients from the asset matrix, not degrees, radians, normalized anatomical measurements, or direct joint-angle values. Quaternion channels are not Euler angles. A non-zero coefficient establishes a mathematical dependency in the model's linear parameter-transform matrix; it does not by itself establish a perceptually meaningful or isolated anatomical movement. The map therefore supports inspection and controlled calibration experiments, but does not authorize automatic WALK/SIT/STAND/WAVE target-pose verification.

The metadata endpoint rejects non-finite transform-matrix coefficients rather than publishing a misleading influence map. Deterministic fake-model tests cover channel indexing, signed coefficient preservation, and non-finite matrix rejection. They validate the adapter logic, not the contents of a user's licensed MHR asset files.


## Single-parameter finite-difference sensitivity experiment

The optional runtime endpoint `POST /api/v1/pose-sensitivity` compares two forward passes using the same identity and facial-expression inputs: a caller-supplied baseline pose vector and a second vector with exactly one selected, asset-bounded pose parameter perturbed by a non-zero delta. The request is limited to a single parameter index (0–203) and a delta strictly between -1 and 1; both baseline and perturbed values must remain inside that parameter's explicit MHR asset limits. Unbounded parameters are rejected.

The response reports per-joint translation deltas in meters, shortest-arc quaternion angular distance in degrees, scale deltas, and RMS/maximum evaluated-vertex displacement in meters. It also returns the asset-derived linear transform-channel coefficients for context. This is a model finite-difference experiment, not an anatomical measurement: quaternion angular distance is not a named joint angle, and mesh displacement does not establish semantic motion quality, balance, contact, muscle force, or injury safety. No calibration result is persisted; callers must explicitly save and review experiment output outside this endpoint.

The endpoint runs two serial in-process model evaluations under the runtime lock. It does not schedule background experiments or expose an arbitrary batch interface. Deterministic fake-model tests verify the comparison arithmetic and reject unbounded parameters, invalid ranges, and zero deltas; real MHR asset behavior remains unverified until licensed assets are installed.


### Finite-difference normalization and baseline validity

Sensitivity responses additionally report directional joint translation and scale change per unit of the selected parameter, angular and vertex-displacement magnitudes per absolute parameter unit, alongside the raw finite-step differences. These normalized values are local finite-difference estimates for the exact selected step; they are not global derivatives and may vary with the baseline pose, parameter range, correctives, and step size.

Before either forward pass, every asset-bounded pose parameter in the baseline vector is checked against its own declared limits. This prevents an apparently isolated experiment from starting with unrelated invalid pose inputs. Unbounded parameters retain the runtime's existing policy and are not assigned invented limits.


The finite-difference delta must have magnitude of at least `1e-8` parameter units. This is a numerical-stability floor to avoid division by effectively zero when reporting per-parameter-unit estimates; it is not an anatomical or model-derived motion threshold.
