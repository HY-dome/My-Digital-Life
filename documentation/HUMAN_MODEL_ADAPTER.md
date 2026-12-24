# Human Model Adapter Contract

The browser renderer must not depend on one vendor's bone names or one animation pack. The adapter is the boundary between a loaded human asset and the simulation runtime.

## Runtime contract

Implemented in apps/web/src/human-model-adapter.ts:
- Construct GltfHumanModelAdapter from a loaded Three.js scene and its clips.
- inventory discovers actual bone names, mesh names, morph-target names and clip durations.
- playAnimation(name, loop, fadeSeconds) performs exact, case-sensitive clip lookup and returns false when absent.
- setPose(snapshot) applies named local bone transforms and an optional root transform; it reports applied and missing joints.
- setExpression(weights) applies named morph weights in the range 0..1 and reports unknown names.
- setCameraTarget(target) records a target for the viewport controller; the adapter does not own the camera.
- update(deltaSeconds) advances the animation mixer.
- dispose() stops mixer actions and releases adapter-owned references. The viewport remains responsible for GPU geometry and material disposal.

## Pose snapshot v1

- schemaVersion: 1
- timestampMs: source timestamp in milliseconds
- coordinateSystem: meters, right-handed, +Y up
- root: optional root position/quaternion
- joints: map of exact target bone name to local position and/or quaternion

Quaternions use [x, y, z, w] order. Joint transforms are local to the parent bone. This is a transport contract, not yet a MuJoCo retargeter. Do not send MuJoCo body transforms directly until a reviewed mapping defines source frame, target bone, rest-pose offset, axis conversion and scale.

## Facial expression rules

Morph targets are discovered at runtime per mesh. Names are not assumed to be universal. A future expression manifest must map semantic channels (for example, blink or smile) to exact asset-specific morph names and define conflict/blending behavior. Values are clamped to 0..1.

Three.js exposes morph targets through mesh dictionaries and influence arrays; glTF animation clips are advanced through an AnimationMixer. The adapter follows those runtime concepts rather than inventing a custom deformation format.

## Safety and correctness

- Missing bones, morph targets and animation clips must be reported, not silently substituted.
- No arbitrary model-provided script execution.
- No external device or real-world actuator control.
- PAUSE and STOP remain owned by the simulation controller, not by an AI model.
- The adapter does not claim physiological, anatomical or biomechanical accuracy.

## Remaining integration work

1. Wire the viewport to instantiate and use this adapter rather than owning a second animation mixer.
2. Surface the runtime inventory in a developer diagnostics panel.
3. Add a rig-specific manifest only after an actual licensed GLB is selected and inspected.
4. Implement retargeting with explicit rest-pose and coordinate conversions before connecting MS-Human-700/MuJoCo.
5. Add automated tests for exact clip lookup, missing bones, morph clamping and incompatible pose schemas.
