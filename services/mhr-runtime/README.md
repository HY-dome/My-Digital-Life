# MHR Runtime Service

This isolated CPU-first service adapts Meta's official PyTorch-only MHR API to the web application's `/api/v1/deform` contract.

## Canonical runtime entry point

`app.py` at this directory's root is the sole runtime implementation and is the module launched by the Docker image as `app:app`. The former `app/main.py` and `app/schemas.py` copies were removed because they implemented a second, divergent API path that was not used by the image or CI contract checks. The remaining `app/skeleton.py` module is a separately tested serialization utility; it is not an ASGI entry point. Keep Docker, CI, local commands, and future runtime changes aligned with the root `app.py` and `schemas.py` contract.

## Prepare model assets

The pinned MHR release supports converted PyTorch-only assets without PyMomentum. Use a Python 3.12 environment and download LOD 1 into the host-mounted directory:

```bash
python -m venv .venv-mhr
# Activate the environment, then:
python -m pip install "mhr==1.2.2"
mhr-download-assets --lod 1 --release v1.2.2 --dest runtime-assets/mhr
```

The command pins the asset release to `v1.2.2`, matching the `mhr==1.2.2` Python package and the upstream source commit recorded in this project. The downloader extracts files into `runtime-assets/mhr/assets/`. The runtime expects `rig.npz` and `lod1.npz` there. For converted LOD assets, the upstream downloader checks each downloaded bundle against the SHA-256 values in that release’s manifest before extraction. Do not omit `--release v1.2.2`: the downloader otherwise defaults to `latest`, which could silently pair newer assets with the pinned runtime package.

After the download completes, run the project's local preflight from the repository root:

```bash
python tools/verify_mhr_runtime_assets.py \
  --assets runtime-assets/mhr/assets \
  --json-out runtime-assets/mhr-preflight.json
```

This loads the pinned MHR package through the same runtime adapter, performs a neutral-pose inference, checks the 127-joint output and vertex count, and records SHA-256 hashes for the two required NPZ files. It does not download files or copy model assets into Git. A successful preflight is a runtime smoke test, not a visual/anatomical or legal acceptance decision.

Do not commit downloaded weights. Preserve the release manifest and review the exact model-asset terms before redistribution. The MHR repository declares Apache-2.0 for its source; this project does not assume that the source license automatically grants redistribution rights for every separately distributed asset.

## Start

From the repository root:

```bash
docker compose --profile mhr up --build mhr-runtime
```

Health endpoint: `http://127.0.0.1:8892/health`. The service remains unavailable until the assets load. The container runs unprivileged and mounts model files read-only.

## Request contract

The service accepts exactly 45 identity coefficients, 204 pose parameters and 72 facial-expression coefficients. Every value must be finite. It returns little-endian float32 XYZ vertices encoded as Base64 and the 127-joint global skeleton. MHR's native centimeter translations and mesh vertices are converted to meters; quaternion order is XYZW and scale remains multiplicative.

A `GET /api/v1/topology` endpoint returns the native LOD 1 triangle indices as Base64 little-endian uint32 values, together with vertex and triangle counts. The service validates that every face is triangular, integer-valued and references an existing vertex. The topology must be paired with the exact MHR vertex buffer; do not reuse it with an unrelated GLB mesh. MHR deformation vertices are already evaluated model geometry, so render them as a standalone mesh rather than applying the same pose a second time through a GLTF `SkinnedMesh`.
Pose correctives are enabled in runtime inference. The official glTF exporter does not include the full pose-corrective network, so runtime deformation and static GLB playback are not expected to have identical deformation fidelity.

## Current limits

- CPU inference only; GPU deployment is a separate optimization.
- LOD 1 only.
- No automatic asset download, autonomous behavior, user data persistence, or internet-facing port bind.
- Default vertex ceiling: 1,000,000.
- A ready health response proves model loading, not visual/anatomical acceptance. Browser review remains required.
