# Sandbox triangle-surface geometry

## Purpose

`apps/api/app/ai/surface_collision.py` provides a small, validated geometry
substrate for later skeletal-surface proximity, collision, and tendon-path
work. It accepts caller-supplied meter-space vertices and indexed triangles.
It does not load MHR assets, infer mesh correspondence, or alter the current
rig or rigid-body integration.

## Current queries

- Mesh construction validates finite bounded vertices, triangle index types
  and ranges, repeated indices, and degenerate faces.
- Closest-point queries return the nearest face, point, distance, barycentric
  coordinates, and winding-derived unit normal.
- Segment queries return the earliest segment/triangle intersection and its
  barycentric coordinates, or `null` when no hit exists.
- Both queries are deterministic. Their current implementation scans faces
  linearly, with an AABB lower-bound prune in closest-point queries.

## Explicit limitations

- This is not a complete collision detector or contact solver.
- A deterministic BVH acceleration layer is available in `surface_bvh.py`,
  including closest-point and segment traversal plus vertex-only refitting.
  Randomized differential tests compare it with the brute-force reference.
  Production-scale performance and real MHR mesh behavior remain unbenchmarked.
- It does not compute signed inside/outside distance, continuous collision
  response, frictional contact, or deformable-body contact.
- Triangle winding determines the returned normal; the module does not
  repair inconsistent winding or establish anatomical orientation.
- Basic explicit linear-blend surface skinning is available in
  `surface_skinning.py`; it requires caller-supplied bind/current joint
  transforms and per-vertex weights. It is not an anatomical skin model.
- A one-sided bone-surface clearance primitive is available in
  `surface_constraints.py`. It queries a bone BVH and pushes surface vertices
  along caller-supplied outward directions to satisfy a minimum signed gap.
  It is a position correction only: it does not infer anatomical inside/outside,
  distribute strain, preserve volume, solve contact forces, or prevent all
  self-intersections. Direction fields must be validated against the chosen
  anatomical asset before use.
- `surface_pipeline.py` composes LBS skinning, one-sided bone clearance, and
  a final BVH refit. Its returned hierarchy is synchronized to the corrected
  surface, but this does not make the operation a contact solver.
- No tendon wrapping, sliding, friction, or full deformable contact solver is
  implemented.
- Geometry must be supplied from an explicitly verified asset/topology path.
  Vertex-count equality alone is not proof of mesh correspondence.
- The implementation is sandbox-only and is not a controller for real bodies
  or physical devices.
