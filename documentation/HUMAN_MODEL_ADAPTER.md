# Human model integration

## Current viewer

The web client uses Three.js, `GLTFLoader`, and `OrbitControls`. It loads:

`/assets/human/human.glb`

The viewer automatically centers and scales the loaded scene to a nominal display height. Orbit and zoom are enabled. Missing assets are reported explicitly rather than replaced with a fake anatomical figure.

## Asset requirements

Prefer a complete rigged humanoid GLB with:
- Human-readable skeleton and stable joint naming
- PBR materials and texture references embedded or locally packaged
- Documented license and redistribution rights
- Optional facial morph targets / blend shapes
- A neutral rest pose and documented forward/up axes

## Next adapter boundary

The renderer should not own simulation state. The planned adapter contract is:

```ts
interface HumanModelAdapter {
  loadModel(url: string): Promise<void>;
  setPose(joints: Record<string, number>): void;
  playAnimation(name: string, options?: { loop?: boolean; speed?: number }): void;
  setExpression(name: string, intensity?: number): void;
  setCameraTarget(target: [number, number, number]): void;
  dispose(): void;
}
```

Animation retargeting and action-to-joint mapping are separate milestones. The current API accepts command labels but does not yet drive a rig or produce locomotion.
