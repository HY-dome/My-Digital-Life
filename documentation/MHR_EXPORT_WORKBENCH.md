# MHR Export Workbench (separate from the application API)

Status: documented build procedure; **not yet executed**. No MHR model weights or generated GLB are included in this repository.

## Why it is separate

The current API container uses Python 3.11. The current MHR project requires Python 3.12 or newer, and the official glTF export utility requires PyMomentum. Keep MHR in an isolated Python 3.12+ workbench. Do not add MHR/PyTorch/PyMomentum dependencies to `apps/api`.

## Upstream

- Source: https://github.com/facebookresearch/MHR
- Export instructions: https://github.com/facebookresearch/MHR/tree/main/tools/mhr_export
- License declared by the upstream repository: Apache-2.0 (verify the exact release and every downloaded asset's terms before redistribution).

Before starting, record an immutable upstream commit and release in the project compliance registers. Do not use a moving `main` branch as the reproducible build identity.

## Prepare the workbench

On a machine with Git and Pixi installed:

```bash
git clone https://github.com/facebookresearch/MHR.git third_party/MHR
cd third_party/MHR
git checkout <reviewed-tag-or-commit>
pixi install
pixi run download-assets
```

The upstream Pixi environment defines the Python 3.12 toolchain and PyMomentum dependency. The asset download is a separate action; review the asset terms and preserve the downloaded release metadata before using it.

## Export a rest-pose GLB

From the pinned MHR repository root:

```bash
python tools/mhr_export/export_gltf.py --output mhr-rest.glb
```

The upstream exporter documents a skinned mesh and 127-joint skeleton, 45 identity and 72 facial-expression morph targets, with meter units and Y-up coordinates.

## Export a motion GLB

The official exporter accepts an NPZ file with these arrays:

- `model_parameters`: shape `[frames, 204]`
- `identity_coeffs`: shape `[45]`, `[1, 45]`, or `[frames, 45]`
- `face_expr_coeffs`: optional shape `[frames, 72]`

Example invocation after creating and reviewing a valid motion NPZ:

```bash
python tools/mhr_export/export_gltf.py --input reviewed-motion.npz --output reviewed-motion.glb --fps 30 --lod 1
```

This command exports the supplied motion parameters; it does not create natural walking, waving or other behavior automatically. Motion data must be independently sourced or authored with documented rights.

## Known exporter limitation

The official exporter does not export MHR pose-corrective deformation. Its upstream documentation reports average vertex differences of 1–4 mm and up to 1–5 cm near strongly bent joints for random poses. Do not claim full MHR deformation fidelity from the exported GLB. Assess the visual result for the actual intended motions before accepting the asset.

## Install into this project only after review

Copy the approved result to:

```text
apps/web/public/assets/human/human.glb
```

Then:

1. Record asset source, release/commit, exact download source, SHA-256, creator, license, attribution, modifications and redistribution rights in `ASSET_ATTRIBUTION.md` and `MODEL_LICENSES.md`.
2. Inspect the exported GLB's actual animation names; update `apps/web/src/human-rig-manifest.json` to exact case-sensitive names. Remove unsupported actions.
3. Verify skeleton hierarchy, rest pose, root motion, axis orientation, mesh materials, morph targets and animation duration.
4. Run the browser build and manual viewer checks: load, orbit, zoom, each mapped action, action interruption, pause, stop and return-to-idle.
5. Measure asset size, texture memory, draw calls and frame rate on a representative device.

Never commit the upstream downloaded weights, source assets or generated GLB until the asset-level terms have been reviewed and approved. The current project intentionally contains no third-party human model asset.
