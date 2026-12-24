# Human Model Adapter Contract

The browser renderer must not depend on one vendor's bone names or one animation pack. The adapter is the boundary between a loaded human asset and the simulation runtime.

## Runtime contract

Implemented in apps/web/src/human-model-adapter.ts:
- Construct GltfHumanModelAdapter from a loaded Three.js scene, its clips and the viewport's uniform model-to-world scale.
- inventory discovers actual bone names, mesh names, morph-target names and clip durations.
- playAnimation(name, loop, fadeSeconds) performs exact, case-sensitive clip lookup and returns false when absent.
- setAnimationFinishedHandler(handler) reports the name of the active clip when its one-shot animation completes. The viewport uses this event to honor returnToIdle without estimating duration.
- setPose(snapshot) applies named local bone transforms and an optional root transform; it reports applied and missing joints.
- setExpression(weights) applies finite named morph coefficients unchanged and reports unknown names. All values are validated before any mesh is mutated.
- setCameraTarget(target) records a target for the viewport controller; the adapter does not own the camera.
- setTimeScale(scale) controls the mixer; zero pauses playback.
- update(deltaSeconds) advances the animation mixer.
- dispose() unregisters the mixer completion listener, stops actions and releases adapter-owned references. The viewport remains responsible for GPU geometry and material disposal.

## Pose snapshot v1 and units

- schemaVersion: 1
- timestampMs: source timestamp in milliseconds
- coordinateSystem: meters, right-handed, +Y up
- root.position: viewport world-space translation in meters. The viewer's normalized scene uses meters.
- root.quaternion: root orientation relative to the viewport scene.
- joints: exact target bone names with local position in meters and/or local quaternion
- joint positions are converted from meters to the GLB's native local units by dividing by the uniform modelToWorldScale supplied when the adapter is constructed.
- quaternions use [x, y, z, w] order; rotations are local to the parent bone.

The viewport scales the GLB root to a nominal 1.75 m presentation height. This visual normalization does not change the source asset's native units. A physics bridge must pass the matching scale or perform an explicit conversion. Do not send raw MuJoCo body transforms directly until a reviewed mapping defines source frame, target bone, rest-pose offset, axis conversion, scale and root-motion policy.

This is a transport contract, not yet a MuJoCo retargeter. Partial snapshots change only the joints included in the snapshot; unspecified joints retain their current transforms.

## MHR compatibility notes

The official [Meta MHR repository](https://github.com/facebookresearch/MHR) documents 45 identity coefficients and 72 facial-expression coefficients. The official [glTF exporter guide](https://github.com/facebookresearch/MHR/tree/main/tools/mhr_export) exports the skinned mesh, 127-joint skeleton and morph-target weights in meters with +Y up. MHR expression coefficients are signed (typical range -1..1), while identity coefficients may extend to -3..3. The generic adapter therefore preserves finite morph coefficients rather than imposing a generic 0..1 clamp. This does not replace per-asset inspection or license review.

## Facial expression rules

Morph targets are discovered at runtime per mesh. Names are not assumed to be universal. A future expression manifest must map semantic channels (for example, blink or smile) to exact asset-specific morph names and define conflict/blending behavior. Finite morph coefficients are passed through unchanged; they are not clamped to 0..1. This is required for MHR, whose 72 expression coefficients are signed (typical range -1..1) and whose 45 identity coefficients may extend beyond that interval (typical range -3..3). A UI or model-specific controller must enforce its own reviewed ranges; the generic adapter preserves source coefficients. Non-finite values are rejected.

## Safety and correctness

- Missing bones, morph targets and animation clips must be reported, not silently substituted.
- Non-finite pose coordinates and morph weights are rejected.
- Pose snapshots are validated completely before any bone or root transform is mutated, preventing partial application when a later field is invalid.
- No arbitrary model-provided script execution.
- No external device or real-world actuator control.
- PAUSE and STOP remain owned by the simulation controller, not by an AI model.
- The adapter does not claim physiological, anatomical or biomechanical accuracy.

## Remaining integration work

1. Extend automated tests for exact clip lookup, finished-event handling, missing bones, atomic morph validation and incompatible pose schemas.
2. Add an asset-specific semantic expression manifest after a real licensed GLB is selected and inspected.
3. Implement and validate explicit MuJoCo-to-GLB retargeting with rest-pose and coordinate conversions.
