# Sandbox linear-blend surface skinning

`apps/api/app/ai/surface_skinning.py` deforms a validated bind-pose triangle
surface from explicit per-vertex joint influences and paired bind/current
global joint transforms. It uses normalized linear-blend skinning (LBS): each
vertex is transformed from model space into each influencing joint's bind
frame, transformed by that joint's current global transform, and blended by
the supplied weights.

## Input contract

- Bind surface vertices are meter-space coordinates in the same model frame
  used by both transform lists.
- Bind and current transform lists must contain the same unique joint names.
- Each transform supplies global position, normalized XYZW rotation (the
  implementation normalizes it), and positive uniform scale.
- Each vertex supplies 1–8 named joint influences with finite nonnegative
  weights summing to one.
- Triangle topology is preserved and the resulting surface is revalidated.

## Limits and safety

This is a basic LBS implementation, not an anatomical skin model. It does not
infer weights or bind transforms, implement dual-quaternion skinning, preserve
volume under large rotations, model fascia/fat/skin sliding, solve contact,
or validate MHR-to-rig correspondence. Poor weights can produce collapsing
or self-intersecting surfaces. No MHR assets are bundled or assumed. Keep this
path sandbox-only; it is not a physical-device controller.

## Skinning-to-BVH integration

`skin_surface_and_refit_bvh(...)` skins the bind surface and refits a
previously built BVH. It requires the BVH to contain the exact same bind
surface (not merely matching triangle indices), then returns the posed
surface and its refitted hierarchy together.

## Composed skinning and clearance pipeline

`apps/api/app/ai/surface_pipeline.py` exposes
`skin_and_constrain_surface(...)`, composing the stages in this order:

1. Deform the bind surface with the supplied LBS weights and current joint
   transforms.
2. Query the supplied bone BVH and apply the one-sided clearance correction
   using one caller-supplied outward direction per posed surface vertex.
3. Refit the bind surface BVH against the final constrained vertices.

The returned tuple contains the final constrained surface, a BVH whose
`surface` is exactly that final surface, and the clearance report. The bind
BVH must reference the exact bind surface. All positions and directions must
share one meter-space model coordinate frame.

This is a position-correction pipeline, not a physical contact solver. It
does not infer anatomical directions, distribute strain, preserve volume,
prevent all self-intersections, schedule animation frames, or validate
MHR-to-rig correspondence. Refit quality can degrade under large or highly
nonuniform deformation; rebuild policy and production performance benchmarks
remain future work. Keep this path sandbox-only.

## Relationship to the MHR runtime

The MHR `/api/v1/deform` endpoint already returns a fully deformed vertex
buffer together with global skeleton transforms. For that native response,
construct the matching indexed geometry from `/api/v1/topology` and update
its positions directly; do not run LBS over those already-deformed vertices.
The generic LBS/clearance pipeline above is for a separately supplied bind
surface with independently verified weights and bind transforms. It is not
currently wired as a second deformation stage in the MHR runtime controller.
