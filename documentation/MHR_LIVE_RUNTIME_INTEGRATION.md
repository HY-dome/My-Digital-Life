# MHR live runtime integration plan

## Decision

Use Meta's official MHR Web Viewer as the technical reference for the first live parametric-human runtime, while keeping the existing React/Three.js control center as the product shell. Do not copy the viewer wholesale or replace the current API.

Official upstream:
- MHR: https://github.com/facebookresearch/MHR
- Web Viewer guide: https://github.com/facebookresearch/MHR/blob/main/web-viewer/README.md

The upstream viewer already combines a Three.js browser renderer with a local Flask service that evaluates the TorchScript MHR model. Its documented controls cover pose, identity and facial expression parameters; it supports LOD selection, pose-corrective deformation, geometry/joint inspection, and GLB/USD/OBJ export. It uses a persistent mesh and updates its position buffer rather than rebuilding the scene for every parameter edit.

## Service boundary

Keep the current API container on Python 3.11. The current MHR project requires Python 3.12 or later for its supported toolchain, so the MHR runtime must be an isolated optional service with its own pinned environment. Do not mix its dependencies into apps/api/requirements.txt.

Planned topology:

```text
React control center (existing)
  | REST commands / runtime state
  | MHR parameter controls and streamed geometry
  v
MHR runtime service (isolated Python 3.12+)
  | official TorchScript MHR inference
  | pose / identity / expression / LOD / correctives
  v
licensed MHR model assets

Existing FastAPI simulation API (Python 3.11)
  | life instance, command policy, PAUSE / STOP
  v
PostgreSQL (durable entity-scoped state) + Redis (transient coordination)
```

The MHR runtime is a model-evaluation service, not the authority for life autonomy or safety. PAUSE and STOP remain enforced by the simulation controller and must be able to suspend or reject incoming parameter updates. The MHR process must bind to loopback/private Compose networking and must not expose an unauthenticated public inference endpoint.

## Integration stages

1. **Asset and license gate**
   - Pin an exact upstream MHR release or commit.
   - Record code license, model-weight terms, mesh/FBX terms, topology mappings and redistribution conditions separately.
   - Download model assets only through the official documented mechanism after terms are reviewed.
   - Do not commit model weights or generated human assets into this repository until redistribution permission is confirmed.

2. **Isolated runtime**
   - Add an optional `mhr-runtime` service and dedicated Python 3.12+ environment.
   - Expose health, metadata, parameter update, reset, geometry/joint and export operations only on the private Compose network.
   - Add request validation, bounded parameter ranges, payload limits, request timeouts and single-character state ownership.
   - Keep API and MHR service dependencies independent.

3. **Browser integration**
   - Keep Three.js as the rendering boundary.
   - Reuse the existing viewport lifecycle and diagnostics; do not mount two competing renderers into the same canvas.
   - Replace the placeholder GLB-only loading path with an MHR geometry adapter once the service protocol is implemented and tested.
   - Use a persistent mesh with updated vertex buffers; update skinning/skeleton and morph state coherently.
   - Display the actual model metadata and parameter definitions returned by the service. Do not invent semantic names for coefficients.

4. **Verification**
   - Unit-test parameter validation, reset behavior, finite geometry, topology/index bounds, coordinate units and pause/stop behavior.
   - Integration-test the service with official model assets in an opt-in CI job; do not make normal CI download large or license-gated assets.
   - Browser-test camera controls, mesh updates, LOD changes, expression changes and recovery after service disconnect.
   - Keep a static GLB fallback for offline preview, but label it clearly as fallback rather than live parametric simulation.

## Current implementation status

- The existing GLTF adapter and viewport diagnostics are implemented in the main Web app.
- The collapsible rig inventory now displays actual bone names, mesh names, morph target names and animation clip durations after a GLB loads.
- The API uses SQLAlchemy-backed PostgreSQL records and migrations for durable life, simulation, cognition, memory and body-state data. Redis is provisioned for transient coordination; it is not the source of truth.
- The isolated MHR runtime, native topology endpoint, persistent Three.js surface, one-shot inference path, semantic expression metadata and asset-derived pose metadata are implemented in code. The API also exposes authenticated MHR rig registration and revision-guarded frame-ingestion routes. The latest GitHub Actions runs did not allocate runners, so they provide no build or test evidence. Actual model assets are not bundled; real-asset inference and browser deformation remain unverified.
- No human GLB, MHR weights or third-party human asset is bundled in this repository.

## Upstream facts and compatibility

The official MHR repository describes 45 identity coefficients, 204 pose/model parameters and 72 facial-expression coefficients. The documented typical ranges are approximately -3..3 for identity and -1..1 for expression. These are model parameter ranges, not generic glTF morph-target constraints.

The official Web Viewer README documents Python 3.12+, Node/npm, a local Flask server, official MHR model assets and a Three.js browser client. It binds to 127.0.0.1 by default. The upstream repository declares Apache-2.0 for its code, but each model asset and downloadable release component still requires its own terms review.


## Native MHR surface rendering path

The runtime now exposes the model's native triangle topology separately from per-frame deformation data. The browser-side `MhrTopologyClient` creates a persistent indexed `BufferGeometry`; each accepted deformation response can then update its position attribute. This is the preferred first browser-rendering path because it displays the evaluated MHR surface directly and avoids pretending that the repository's missing placeholder GLB is a compatible target rig.

The independent GLTF path remains useful for licensed third-party characters, but only after explicit MHR-to-target joint calibration and visual validation. Do not combine already-deformed MHR vertices with a second skinning pass on a target GLTF mesh.


## Primary browser viewport: native MHR surface

The main application mounts `MhrNativeViewport` rather than requiring the placeholder GLB. It connects to the MHR runtime (default browser endpoint `http://127.0.0.1:8892`, override with `VITE_MHR_API_URL`), fetches the LOD 1 topology once, requests one neutral deformation using zeroed 45 identity / 204 pose / 72 face-expression coefficients, and renders the resulting native indexed surface in Three.js. A retry control re-runs the connection after the runtime or model assets become available. When model assets are present, the viewport also exposes asset-derived pose parameter names, ranges and affected-joint information.

This is intentionally a **single neutral inference** for initial viewport loading, not a continuous animation loop. The standalone `MhrNativeSurfaceController` owns one persistent mesh, rejects overlapping requests and vertex-count mismatches, and exposes explicit pause/resume/stop/dispose lifecycle operations. A separate authenticated API path can now register an MHR skeleton as a sandbox rig and ingest later skeleton frames with optimistic pose-revision checks. The browser frame ingestor is not yet wired to automatically post each accepted frame to that API, and continuous MHR inference/frame scheduling remains unfinished. The existing GLTF `HumanViewport` remains available as a distinct path for licensed target characters and reviewed retargeting.

The viewport can only show a real human surface after the user has installed the licensed MHR LOD 1 runtime assets under `runtime-assets/mhr/assets` and started the optional Compose profile. Missing assets or an unavailable runtime are reported visibly; the UI does not substitute a fake human mesh.


## Semantic facial expression control

The MHR service exposes `GET /api/v1/metadata`, sourced from the installed official MHR package's `FACE_EXPRESSION_NAMES`. The browser loads all 72 semantic names and offers a one-expression-at-a-time control. Applying a value sends a new one-shot inference with a 72-element expression vector, setting the selected coefficient and zeroing the others. The official MHR v1.x Web Viewer defines the expression coefficient range as [-1, 1]; this UI follows that range. These are artist-authored semantic blendshapes, not generic PCA dimensions.

The control is deliberately explicit (select, adjust, apply) so slider movement does not flood the CPU inference service. Continuous facial animation, speech-driven visemes, and combining multiple simultaneous expressions are not implemented yet.


## Asset-derived 204-dimensional pose parameter metadata

The MHR service derives the 204 pose input names from the pinned package's `character_torch.parameter_transform.parameter_names`, and derives limits from `character_torch.parameter_limits`. The 204 input dimensions are transformed into the local joint parameter vector by MHR's official parameter-transform matrix; they must not be relabeled as arbitrary per-joint Euler angles. Per-parameter joint influence lists are computed from the non-zero rows of that matrix against the official 127-joint skeleton.

The browser exposes one named pose parameter at a time and sends a single explicit inference when the user presses APPLY POSE PARAMETER. Existing pose and expression coefficient vectors are retained between edits. This is a low-level model control surface, not a semantic action library or continuous animation system. Without installed model assets, the metadata endpoint reports that pose metadata is unavailable rather than inventing names or ranges.


## Identity coefficient control

The native viewport exposes the 45 MHR identity/body-shape coefficients using the official [-3, 3] coefficient range. These are latent shape blendshape coefficients, not named anatomical measurements such as height, shoulder width or weight. Each explicit Apply action performs one inference while preserving the current 204 pose parameters and 72 facial-expression coefficients. The three coefficient groups are kept separate in the request and in browser state.


## Validated coefficient keyframe timeline

A pure browser module now validates and samples complete MHR keyframes across identity, pose and facial-expression coefficient groups. It enforces strict timestamps, bounded clip size/duration, finite vectors, identity/expression ranges and asset-derived pose limits. Pose dimensions without explicit finite limits are locked to zero in timeline data rather than assigned guessed ranges.

The playback controller is scheduler-injected for deterministic testing and drops overdue samples while an inference callback is still in flight; it never builds an unbounded inference queue. Pause/stop abort the current callback. The native viewport now exposes manual keyframe capture, clip duration, capture-time selection, and PLAY/PAUSE/STOP controls. Playback validates the clip against the currently loaded 45 identity, 204 pose and 72 expression metadata, then sends linearly interpolated samples through the persistent MHR surface. Requests are serialized; late frames are dropped instead of queued, and cancellation retains the in-flight guard until the network request settles. This remains a low-level keyframe editor, not a semantic action library; it does not prove natural human movement. Such actions require reviewed keyframes, actual MHR asset inference and visual validation.



### Keyframe management and portable motion clips

The timeline now includes an ordered keyframe strip, timestamp selection and deletion of non-zero keyframes while protecting the required start frame. Export/import uses the inert, versioned `mhr-motion-clip/v1` JSON document. It stores the MHR model family and coefficient dimensions (45 identity, 204 pose, 72 facial expression), but never bundles weights, mesh assets or executable code.

Import enforces an 8 MiB file limit and validates the full document against the active model metadata before changing browser state. Schema/model mismatches, malformed vectors, non-finite values, invalid timestamps, clip limits and out-of-range coefficients are rejected. Explicit pose limits remain authoritative; pose dimensions without explicit limits must stay zero. This is a portable parameter animation format, not a semantic action or motion-capture format.


For stronger compatibility checks, each clip also carries the active identity range and ordered pose parameter names. Import requires exact equality with the loaded runtime metadata, not merely matching vector lengths; this guards against a different pose-parameter mapping under the same nominal MHR version. The UI serializes import against timeline editing so a delayed file read cannot overwrite concurrent edits.


Motion document compatibility also compares all 72 ordered official facial expression names, alongside the pose parameter mapping and identity range. A matching vector length alone is not sufficient to authorize playback against a different semantic mapping.

For externally supplied indexed geometry, use
`verifyMhrGeometryTopology(...)` to compare every triangle index in order
against the runtime topology. Prefer `updateMhrGeometryAfterTopologyCheck(...)` when
applying an MHR deformation payload to such a target: it verifies topology
first and rejects a mismatch before changing vertex positions. The native
viewport instead creates its geometry directly from the runtime topology
response and checks that the later deformation vertex count matches that
loaded geometry. Neither path alone proves that an arbitrary GLB has matching
coordinate axes, rest pose, or skeleton semantics.


Important boundary: exact triangle-index comparison verifies connectivity only. It does not prove that two assets assign the same semantic vertex to each index, nor does it prove matching coordinate axes or rest pose. The topology-check update helper must only be used for an external target after vertex correspondence has been independently established from the licensed asset's documented mapping or a verified neutral/rest-pose comparison. Otherwise, use the native geometry created directly from the MHR topology response; do not apply MHR deformation buffers to an arbitrary GLB.


## MHR frame ingestion into the sandbox body rig

The API now provides `apply_mhr_skeleton_pose` for a registered `mhr_global_converted_v1` rig. It accepts a later global skeleton frame only when joint indices, names and parent indices match the registered rig. It converts each global joint rotation into a parent-local rotation, derives the delta relative to the registered rest rotation, and persists the resulting pose through the existing joint-limit-aware forward-kinematics path. Root translation is preserved separately.

This adapter deliberately supports rotation and root translation updates only. It rejects changed parent-relative bone offsets and unsupported global scale changes; it is not a general retargeter and does not infer semantic correspondence between different skeletons. The input frame must use meters, XYZW quaternions and multiplicative uniform scale semantics.

A regression test covers a root translation plus child-joint rotation update and rejection of a changed bone offset. The test has been committed but has not yet been executed because the current GitHub Actions runner-allocation problem prevents job steps from starting. Actual MHR asset inference is still unverified.


## Authenticated API bridge for MHR skeleton frames

An authenticated caller can first create a sandbox simulation and an agent object, then register the current MHR global skeleton. The setup routes are `POST /api/v1/life/{entity_id}/simulations` and `POST /api/v1/life/{entity_id}/simulations/{simulation_id}/objects` (send `kind: "agent"` for the body object).

- `POST /api/v1/life/{entity_id}/simulations/{simulation_id}/objects/{object_id}/mhr-rig`
- JSON body: `{"skeleton": <MHR global skeleton>, "joint_limits": {}}`

The returned `rig_id` identifies the registered MHR rig. Later frames are submitted to:

- `POST /api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/frames`
- JSON body: `{"expected_revision": 0, "skeleton": <MHR global skeleton>}`

The caller must send the current persisted pose revision; the first frame uses revision 0 when no pose exists. A successful update returns the new pose revision. A stale revision is rejected with HTTP 409; invalid hierarchy, offset, scale or transform data is rejected with HTTP 422. Request bodies are capped before JSON parsing and the API's bearer-token and life-ownership checks apply.

This bridge persists a validated sandbox pose; it does not itself run MHR inference or guarantee that a model asset is installed. The React app now creates the sandbox simulation and agent object after life creation, then the viewport publishes each successful MHR inference skeleton to the authenticated API bridge. The app registers the rig on the first accepted skeleton and serializes subsequent frame writes with the returned pose revision. Writes are coalesced to at most one durable snapshot every 500 ms; the Three.js render loop itself never writes pose records. Pause and emergency stop disable further synchronization until resume/reset. This browser-to-API path is implemented in code, but has not yet passed a reproducible build or end-to-end runtime test.


The API and browser app now cover simulation bootstrap, agent creation, MHR rig registration, and revision-checked skeleton snapshot persistence. The browser sync is deliberately rate-bounded and separate from the high-frequency render loop. A future transient streaming channel may improve visual interpolation without turning every render tick into a durable database write.
