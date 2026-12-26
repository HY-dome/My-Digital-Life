# Human Rig Manifest

The browser viewer uses `src/human-rig-manifest.json` as the explicit contract between UI action IDs and animation clip names embedded in the GLB.

## Rules

- Action IDs are stable application commands: `IDLE`, `WALK`, `TURN`, `SIT`, `STAND`, `WAVE`, and `LOOK`.
- The `clip` value must exactly match a name in the GLB animation array. No fuzzy matching or substring matching is performed.
- `loop: "repeat"` is for sustained states such as idle and walking.
- `loop: "once"` is for finite gestures or transitions. The final pose is held when the clip completes.
- `returnToIdle: true` transitions to the configured IDLE clip after the one-shot clip's real `finished` event. It is not implemented by a guessed timer.
- A one-shot clip without `returnToIdle` holds its final pose until another command arrives.
- If a clip is absent or misspelled, the viewer reports the exact missing mapping and does not pretend the action played.
- `PAUSE` freezes the animation mixer; `STOP` deactivates all animation actions. Both bypass the manifest.

## Model coordinate contract

The manifest records the intended asset units and axes. The current viewer normalizes model height for presentation, but this does not retarget skeletons or convert physics coordinates. The adapter separately tracks that uniform scale so pose positions in meters can be converted to the GLB's native local units. Before connecting a physics engine, verify the GLB's actual units, up/forward axes, root-motion behavior, rest pose, bone hierarchy and joint conventions against the source asset.

## Asset-specific configuration

The committed manifest is a template, not a claim that a particular human asset or its clips are bundled. When a licensed GLB is selected:

1. Inspect its animation names in the GLTF asset.
2. Change each `clip` field to an exact, case-sensitive name.
3. Remove unsupported action mappings rather than inventing clips.
4. Record asset URL, immutable version/commit, checksum, creator, asset-level license and attribution in the compliance registers.
5. Test each mapped action in the target browser, including pause, stop, interruption and return-to-idle.

No GLB is included by this manifest.

## MHR native mesh topology

The MHR runtime exposes `GET /api/v1/topology` with the native LOD's vertex
count, triangle count, index count, and exact uint32 little-endian triangle
index buffer. The browser's `MhrTopologyClient` and
`createMhrBufferGeometry(...)` validate and decode this response into an
indexed Three.js geometry. The geometry can then receive the matching
`/api/v1/deform` vertex payload through
`updateMhrVertexPositionsFromResponse(...)`.

This is the safe native-MHR path: topology is obtained from the same loaded
runtime model rather than inferred from vertex-count equality or guessed GLB
mappings. A separately supplied GLB is still not proven compatible merely
because its vertex count matches. It must have exact vertex ordering and
triangle index correspondence, as well as compatible coordinate basis,
rest pose and rig semantics, before direct MHR data can be applied to it.

The browser also provides `verifyMhrGeometryTopology(...)` for an externally
loaded indexed geometry. It checks the exact vertex count, index count, and
every triangle index in order before marking the geometry as verified.
`updateMhrGeometryAfterTopologyCheck(...)` is the preferred combined operation: it
performs that exact topology check and only then applies the deformation
payload. A geometry with a matching vertex count but a different index order
is rejected without changing its positions. This still does not prove
coordinate-axis, rest-pose, or skeleton-semantic compatibility for an
arbitrary GLB; those require separate asset-specific validation.


Important boundary: exact triangle-index comparison verifies connectivity only. It does not prove that two assets assign the same semantic vertex to each index, nor does it prove matching coordinate axes or rest pose. The topology-check update helper must only be used for an external target after vertex correspondence has been independently established from the licensed asset's documented mapping or a verified neutral/rest-pose comparison. Otherwise, use the native geometry created directly from the MHR topology response; do not apply MHR deformation buffers to an arbitrary GLB.

The external-target update helper additionally requires the explicit caller assertion `vertexCorrespondence: "independently-verified"`. This is an acknowledgement gate, not an automated proof; the application must retain the evidence supporting that assertion. Do not set it merely because vertex counts or triangle indices match.
