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
