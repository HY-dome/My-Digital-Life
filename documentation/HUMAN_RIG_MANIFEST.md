# Human Rig Manifest

The browser viewer uses `src/human-rig-manifest.json` as the explicit contract between UI action IDs and animation clip names embedded in the GLB.

## Rules

- Action IDs are stable application commands: `IDLE`, `WALK`, `TURN`, `SIT`, `STAND`, `WAVE`, and `LOOK`.
- The `clip` value must exactly match a name in the GLB animation array. No fuzzy matching or substring matching is performed.
- `loop: "repeat"` is for sustained states such as idle and walking.
- `loop: "once"` is for finite gestures or transitions. The final pose is held when the clip completes.
- `returnToIdle: true` requests a transition back to the configured IDLE clip after the one-shot clip finishes. Use it only when the clip ends in a pose compatible with the idle animation.
- If a clip is absent or misspelled, the viewer reports the exact missing mapping and does not pretend the action played.
- `PAUSE` freezes the animation mixer; `STOP` deactivates all animation actions. Both bypass the manifest.

## Model coordinate contract

The manifest records the intended asset units and axes. The current viewer normalizes model height for presentation, but this does not retarget skeletons or convert physics coordinates. Before connecting a physics engine, verify the GLB's actual units, up/forward axes, root-motion behavior, rest pose, bone hierarchy and joint conventions against the source asset.

## Asset-specific configuration

The committed manifest is a template, not a claim that a particular human asset or its clips are bundled. When a licensed GLB is selected:

1. Inspect its animation names in the GLTF asset.
2. Change each `clip` field to the exact, case-sensitive name.
3. Remove unsupported action mappings rather than inventing clips.
4. Record asset URL, immutable version/commit, checksum, creator, asset-level license and attribution in the compliance registers.
5. Test each mapped action in the target browser, including pause, stop, interruption and return-to-idle.

No GLB is included by this manifest.
