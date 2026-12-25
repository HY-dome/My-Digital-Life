# MHR Export Workbench (separate from the application API)

Status: reproducible export wrapper added; **the MHR environment and export have not yet been executed**. No MHR model weights or generated GLB are included in this repository.

## Why it is separate

The current API container uses Python 3.11. The official glTF export utility requires PyMomentum; upstream recommends Pixi, and its PyPI wheel guidance currently covers Python 3.12 and 3.13. Keep MHR in an isolated Python 3.12+ workbench. Do not add MHR/PyTorch/PyMomentum dependencies to `apps/api`. On Linux, avoid PyMomentum 0.1.114 or older; upstream documents a crash issue and requires `pymomentum-core` 0.1.115 or newer for the pip extra.

## Upstream

- Source: https://github.com/facebookresearch/MHR
- Evaluated package release: `mhr==1.2.2`; PyPI provenance identifies upstream commit `137525d1f27011afe65e475b9b3071518d43f954`.
- Export instructions: https://github.com/facebookresearch/MHR/tree/main/tools/mhr_export
- Upstream source license: Apache-2.0. The package/source license does not automatically approve redistribution of every downloaded model asset; inspect the exact asset release notices and terms.

Use the immutable commit above as the default reviewed source identity. The wrapper requires a full 40-character SHA and refuses to export if the checkout HEAD differs. If the upstream release is changed, review its source, exporter CLI and asset notices, then update the pin and registers together. Do not use a moving `main` branch as the reproducible build identity.

## Prepare the workbench

On a machine with Git and Pixi installed:

```bash
git clone https://github.com/facebookresearch/MHR.git third_party/MHR
cd third_party/MHR
git checkout 137525d1f27011afe65e475b9b3071518d43f954
pixi install
mhr-download-assets --release v1.2.2 --dest .
```

The upstream Pixi environment defines the Python 3.12 toolchain and PyMomentum dependency. The explicit `--release v1.2.2` pin prevents the default `latest` alias from drifting away from the reviewed source checkout. This legacy archive supplies the FBX/exporter assets; the separate PyTorch runtime service uses converted LOD bundles and is prepared with `mhr-download-assets --lod 1 --release v1.2.2 --dest runtime-assets/mhr`. Review the exact asset terms and preserve the downloaded release metadata before using either set.

## Export with provenance capture

The project wrapper `tools/export_mhr_asset.py` runs the official exporter only from the exact pinned checkout, then writes a JSON provenance record containing the source commit, command, mode, output size, SHA-256, and structural audit. It does not copy the model into the web application or approve redistribution.

After preparing the MHR checkout and downloading/reviewing its assets, run from the My-Digital-Life repository root:

```bash
python tools/export_mhr_asset.py \\
  --checkout third_party/MHR \\
  --expected-commit 137525d1f27011afe65e475b9b3071518d43f954 \\
  --mode rest \\
  --output runtime-assets/mhr-rest.glb
```

For motion, supply a reviewed NPZ and explicit motion settings:

```bash
python tools/export_mhr_asset.py \\
  --checkout third_party/MHR \\
  --expected-commit 137525d1f27011afe65e475b9b3071518d43f954 \\
  --mode motion --input runtime-assets/reviewed-motion.npz \\
  --fps 30 --lod 1 \\
  --output runtime-assets/mhr-motion.glb
```

The default provenance file is written next to the GLB as `.provenance.json`. The `--asset-terms-reviewed` flag only records the operator's attestation; it does not establish legal approval. The report deliberately keeps `redistribution_approved` false. Both rest and motion exports must pass the 127-joint and morph-target structural gates; motion mode also requires an animation channel.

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
