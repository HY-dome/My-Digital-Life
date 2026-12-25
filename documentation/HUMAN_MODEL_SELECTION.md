# Human Model Selection and Integration Decision

Status: research decision for the prototype; no third-party model assets are bundled yet.

## Decision

Use a two-layer human stack rather than expecting one project to provide both a browser-ready character and a physically faithful human:

1. **Visual identity, skeleton, skinning and facial expression:** evaluate Meta's Momentum Human Rig (MHR) as the primary visual-model source. Its repository describes a parametric full-body human with identity, pose and facial-expression controls, multiple LODs, and glTF export tooling. The repository declares Apache-2.0. The project must still record the exact release and the license of every downloaded/converted model asset before redistribution.
2. **Biomechanics and muscle-driven motion:** evaluate MS-Human-700 in MuJoCo as a separate simulation backend. Its upstream project describes a full-body model with 206 joints and 700 muscle actuators, plus locomotion and manipulation variants. The upstream repository declares Apache-2.0. This is a physics model, not a drop-in Three.js character asset.
3. **Browser rendering:** keep the current Three.js GLTF viewer as the rendering boundary. A conversion/export pipeline must produce a browser-tested GLB and a documented mapping from simulation joint/pose state to the visual rig.
4. **Motor-control research and training:** evaluate MyoSuite as an optional environment/tooling layer, not a required runtime dependency in the first browser prototype.

## Upstream references

- Meta MHR: https://github.com/facebookresearch/MHR
- MHR documentation and glTF export entry point: https://github.com/facebookresearch/MHR/tree/main/tools/mhr_export
- MS-Human-700: https://github.com/LNSGroup/ms-human-700
- Google DeepMind MuJoCo Menagerie MS-Human-700 adaptation: https://github.com/google-deepmind/mujoco_menagerie/tree/main/ms_human_700
- MyoSuite: https://github.com/MyoHub/myosuite
- MyoSim model library: https://github.com/MyoHub/myo_sim

These are upstream project references, not a claim that any assets have been copied into this repository.

## Compatibility findings

- MHR's current package metadata requires Python 3.12 or newer. The current API container uses Python 3.11, so MHR should run in a separate model-build/export environment or a dedicated service; do not silently upgrade the API container as a side effect.
- MHR's official glTF exporter writes a skinned mesh with a 127-joint skeleton, 45 identity and 72 facial-expression morph targets, and per-frame joint/morph animation. It exports meters and Y-up. However, the exporter explicitly does not include MHR pose-corrective deformation; its own documentation reports visible differences around strongly bent joints. This limitation must be assessed before claiming anatomical fidelity in the browser. The exporter requires PyMomentum and downloaded MHR assets.\n- MHR's official example exports a rest-pose GLB directly, or exports animation when supplied an NPZ containing model parameters and identity coefficients. This is not an automatic library of named actions: WALK/WAVE/LOOK clips must be generated from licensed motion data or authored motion parameters, then named and mapped in the app manifest.\n- The MHR repository's Apache-2.0 source license does not by itself settle every model-asset or motion-data right. Record the exact asset release, asset-specific terms, source and checksum before committing or redistributing any generated GLB.
- MS-Human-700 is an MJCF/MuJoCo model with detailed biomechanics. It cannot be loaded directly by Three.js GLTFLoader. A bridge is required to exchange poses, joint state, contacts and timing.
- A visually rigged GLB and a biomechanical simulation model may have different skeleton hierarchies, coordinate conventions, units and joint limits. Retargeting must be explicit and tested; matching names alone is insufficient.
- Example wiring after a mesh has been independently verified against the exact MHR export topology:

```ts
import type { MhrDeformResponse } from "./mhr-deform-client";
import { updateMhrVertexPositionsFromResponse } from "./mhr-vertex-buffer";

const applyMhrGeometry = (response: MhrDeformResponse) => {
  updateMhrVertexPositionsFromResponse(verifiedMhrMesh.geometry, response);
};

const runtime = new MhrRigRuntimeController(
  client, ingestor, playback, adapter, reviewedRetargetConfig, applyMhrGeometry
);
```

The geometry updater refreshes positions, vertex normals and bounds. It deliberately does not infer correspondence or rebuild topology.

The one-shot MHR response includes deformed XYZ vertices as well as the global skeleton. The frontend runtime now exposes an optional `applyVertexPayload` callback that runs before a skeleton frame is committed. A caller can connect it to `updateMhrVertexPositionsFromResponse(geometry, response)` only after proving that the target geometry has the exact MHR vertex ordering and topology. Equal vertex counts alone are not proof; the adapter rejects count mismatches but cannot independently establish correspondence. Without this callback, the runtime only ingests the skeleton and does not update mesh vertices.

The one-shot MHR response includes deformed XYZ vertices as well as the global skeleton. The frontend runtime now exposes an optional `applyVertexPayload` callback that runs before a skeleton frame is committed. A caller can connect it to `updateMhrVertexPositionsFromResponse(geometry, response)` only after proving that the target geometry has the exact MHR vertex ordering and topology. Equal vertex counts alone are not proof; the adapter rejects count mismatches but cannot independently establish correspondence. Without this callback, the runtime only ingests the skeleton and does not update mesh vertices.\n\nThe existing frontend animation bridge plays named clips embedded in a GLB. The repository also now contains an explicit skeleton-to-skeleton retargeting function (`buildRetargetPose`) with rest-relative quaternion deltas, opt-in translation, declared basis conversion, one-to-one mapping checks and hierarchy validation. Name-based mapping suggestions remain review-only. This is a tested algorithmic layer, not proof of compatibility with an actual MHR export: no real MHR GLB has been exported or validated in-browser. The application still does not drive individual muscles, solve inverse kinematics, or stream MuJoCo state.

## Asset acceptance checklist

A candidate human asset is accepted only after all of the following are recorded:

- Upstream repository URL, release/tag and immutable commit.
- Exact asset download URL and checksum.
- Copyright holder/author and the license applying to that specific asset, not just the repository source code.
- Whether redistribution, modification and commercial use are permitted.
- Required attribution and notices.
- Skeleton hierarchy, rest pose, units, forward/up axes and root-motion convention.
- Animation clip inventory and clip-to-command mapping.
- Facial blendshape / expression inventory, if present.
- GLB load test in the target browser and a documented visual review.
- Performance measurements for file size, draw calls, texture memory and frame rate.

Do not commit downloaded model weights, meshes, textures or motion data until their individual terms are verified. Do not label a model "licensed" in the UI until the exact asset and its license record have been approved for inclusion.

## Integration sequence

1. Pin upstream versions and complete the asset-level license review.
2. Build a reproducible MHR export environment separate from the Python 3.11 API.
3. Export a rest-pose GLB first using the official exporter, then create a small motion NPZ for a known test motion and export a second GLB. Confirm exact clip names and inspect the 127-joint skeleton, morph targets, meter/Y-up convention and missing pose-corrective limitation. Validate both files in the browser viewer.
4. Add a versioned rig manifest describing bone names, rest pose, axes, units and supported clips.
5. Implement a retargeting adapter between the visual rig and the chosen simulation skeleton.
6. Run MuJoCo as a separate service/process and exchange versioned pose snapshots over a bounded interface.
7. Add deterministic safety validation before any motor command; PAUSE and STOP remain local, synchronous overrides.
8. Add integration tests using a small, legally redistributable fixture model only after its license is confirmed.

## Current repository state

The application currently has a Three.js GLTF loader, named-clip AnimationMixer bridge, structural GLB intake auditor, rig preflight inspection, review-only joint mapping suggestions, and a unit-tested explicit retargeting algorithm. It has no bundled human GLB, no executed MHR export pipeline, no MuJoCo runtime, and no end-to-end validation against an actual MHR rig. This document records the selected research direction and current prototype components, not completed human-model integration.
