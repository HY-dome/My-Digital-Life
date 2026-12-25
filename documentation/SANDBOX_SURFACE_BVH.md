# BVH acceleration for sandbox surface geometry

`apps/api/app/ai/surface_bvh.py` adds a deterministic median-split bounding
volume hierarchy over a validated `TriangleMeshSurface`.

- The builder computes per-triangle AABBs and centroids, splits on the
  longest node axis, and stores bounded-size leaves.
- Closest-point traversal uses point-to-AABB lower bounds for branch pruning.
- Segment traversal uses segment/AABB slab tests and prunes nodes whose entry
  fraction is later than the best triangle hit already found.
- Query results preserve the closest-point and segment-hit result structures
  from `surface_collision.py`.

The BVH is immutable after construction and belongs to the exact surface
instance from which it was built. If vertices or topology change, callers
must rebuild it; silently reusing a stale hierarchy is not supported.

This is still a geometry query accelerator, not a collision response solver.
It does not compute signed distance, deformable contact, friction, tendon
wrapping, or anatomical contact constraints. Build/query performance has not
yet been benchmarked on production MHR meshes. No MHR asset correspondence is
assumed, and all use remains sandbox-only.
