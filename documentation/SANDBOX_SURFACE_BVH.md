# BVH acceleration for sandbox surface geometry

`apps/api/app/ai/surface_bvh.py` adds a deterministic median-split bounding
volume hierarchy over a validated `TriangleMeshSurface`.

- The builder computes per-triangle AABBs and centroids, splits on the
  longest node axis, and stores bounded-size leaves.
- Closest-point traversal uses point-to-AABB lower bounds for branch pruning.
- Segment traversal uses segment/AABB slab tests and prunes nodes whose entry
  fraction is later than the best triangle hit already found. Bounds include a
  scale-aware tolerance matching the narrow-phase triangle test, preventing
  broad-phase false negatives for accepted near-edge hits.
- Query results preserve the closest-point and segment-hit result structures
  from `surface_collision.py`. Exact-distance and exact-fraction ties resolve
  to the lowest face index, matching the brute-force query order.
- `TriangleMeshBVH` instances are created through the validated builder/refit
  paths; direct public construction is disabled to avoid unchecked trees.

The BVH is immutable after construction and belongs to the exact surface
instance from which it was built. For vertex-only deformation with identical
triangle indices and winding, `refit_triangle_mesh_bvh` recomputes all node
bounds while preserving the hierarchy partition. A topology change is
rejected and requires a full rebuild; silently reusing stale bounds is not
supported. Each build captures a normalized SAH-like hierarchy-cost baseline.
`measure_bvh_quality` reports the current cost and its ratio to that baseline;
`should_rebuild_bvh` exposes a configurable threshold (default 2.0) for
recommending a full rebuild after refit. The estimate sums internal-node AABB
surface areas and leaf AABB areas weighted by face count, normalized by the
root AABB surface area. It is a structural heuristic only: it does not predict
elapsed query time, and its threshold should be calibrated with representative
workloads before production use. Refit still costs work proportional to the
hierarchy and faces in its leaves, and has not yet been benchmarked on
production MHR meshes. Differential tests compare randomized closest-point and segment queries against the brute-force implementation, both before deformation and after BVH refit; these are correctness checks, not performance benchmarks.

This is still a geometry query accelerator, not a collision response solver.
It does not compute signed distance, deformable contact, friction, tendon
wrapping, or anatomical contact constraints. Build/query performance has not
yet been benchmarked on production MHR meshes. No MHR asset correspondence is
assumed, and all use remains sandbox-only.
