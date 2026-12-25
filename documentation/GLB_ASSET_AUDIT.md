# Human GLB asset audit

The repository includes a dependency-free structural auditor for candidate glTF 2.0 binary assets. It is an intake gate before a model is copied into the browser app; it does not replace browser rendering, visual review, retargeting tests, or asset-license review.

## Run

From the repository root with Python 3.10+:

```bash
python tools/audit_human_glb.py path/to/candidate.glb --min-joints 100 --json-out glb-audit.json
```

For a motion-ready candidate that must include animation and facial morph targets:

```bash
python tools/audit_human_glb.py path/to/candidate-motion.glb \
  --min-joints 100 --require-animation --require-morph-targets \
  --json-out glb-motion-audit.json
```

The process exits with code 0 only when the container is valid and all requested structural checks pass. A failed check exits with code 1 and remains visible in the JSON report.

Run the auditor's regression suite from the repository root with:

```bash
python -m unittest discover -s tools/tests -p "test_*.py" -v
```

The same test suite runs as the dedicated `human-asset-audit` job in GitHub Actions on pushes to `main` or `develop`.

## What it checks

- GLB magic, version, declared container length, chunk boundaries and JSON payload.
- glTF asset version 2.0.
- Skin count and joint count per skin.
- Mesh count and maximum morph-target count.
- Animation count and names.
- Scene/node counts and declared extensions.
- Node, mesh and skin indices; unique joints; valid skeleton ancestry; inverse-bind accessor type/count.
- Node hierarchy integrity (no cycles, duplicate children or multiple parents) and valid scene roots.
- Primitive attribute/index/material and morph-target accessor references.
- Animation sampler/channel references, target nodes and interpolation values.
- Accessor and bufferView references, bufferView byte-range bounds, and embedded GLB BIN-buffer presence/length consistency.

## Structural reference validation

The auditor rejects invalid cross-references before it reports an asset as structurally valid. This includes skin joints and skeleton ancestry, skinned node mesh/skin links, node graph cycles and multiple parents, scene roots, primitive accessors, morph-target accessors, animation sampler/channel targets, and accessor/bufferView links. These checks validate index and basic type/count relationships; they do not decode every accessor payload or prove that vertex weights, geometry, animation timing, or deformation are correct.

## MHR intake profile

For an MHR export, use a minimum joint count of 100 as a coarse regression gate, then inspect the report for the expected 127-joint rig and facial morph targets. Do not make the audit require an animation on the rest-pose export: named motion clips are a separate export and must be tested independently.

The auditor cannot establish that a file actually contains the expected human anatomy, that the rest pose is correct, that the model uses meters/Y-up, that motion is natural, or that the license permits redistribution. Those remain separate acceptance checks in [Human Model Selection](HUMAN_MODEL_SELECTION.md) and [MHR Export Workbench](MHR_EXPORT_WORKBENCH.md).

## Current status

No human GLB is bundled by this commit. The auditor is ready to run against a candidate file once its source and asset-specific terms have been reviewed. Keep model weights, source assets and generated GLBs out of Git until redistribution rights are explicitly established.
