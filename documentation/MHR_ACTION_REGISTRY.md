# MHR Action Registry Persistence

## Scope

Reviewed MHR action bindings can be restored after a page reload using browser IndexedDB and synchronized to an authenticated, owner-scoped API record. The cloud registry is associated with a digital-life entity and exact MHR model family; the local copy is namespaced by account name and model family. The registry stores inert, versioned JSON metadata and motion keyframes, never executable JavaScript, WebAssembly, or arbitrary scripts.

The viewport prefers the cloud record, falls back to its local copy when cloud access is unavailable or no cloud record exists, and attempts an initial cloud sync when it restores a local-only registry. Cloud writes use optimistic revisions; a stale revision is rejected instead of silently overwriting a concurrent update.

## Lifecycle

- Registering a reviewed motion clip validates its frame dimensions, duration, coefficient ranges, action binding, and active model family before attempting persistence.
- Importing a registry validates the complete document before it replaces the in-memory registry.
- Successful local writes are reported in the viewport status.
- Local and cloud persistence are attempted independently. An IndexedDB failure does not prevent a cloud write; a cloud failure does not discard the local copy.
- The viewport reports local and cloud persistence status separately.
- The existing JSON export/import path remains the portable backup and transfer mechanism.

## Security and evidence limits

- The cloud API requires the owning account's signed session; the shared bootstrap/admin token cannot read or update owner-bound registries.
- Cloud revisions prevent lost updates, but clients must reload and reconcile after HTTP 409 conflicts.
- IndexedDB is still browser-local and is not a backup against browser profile loss. Cloud sync enables another authenticated browser/device to restore the entity's record.
- Account-name namespacing for the local copy prevents accidental cross-account reuse in one browser profile; it is not a cryptographic security boundary. Users sharing a browser profile should use separate OS/browser profiles.
- Registry JSON is data, not executable content. Imports are bounded to 8 MiB and validated against the active runtime metadata.
- The human-review fields are an operator attestation, not a cryptographic reviewer identity or independent semantic verification.
- A valid binding proves that a clip conforms to the MHR data contract. It does not prove that WALK, SIT, STAND, WAVE, or another action label accurately describes the motion.
- Playback completion currently means the final frame was accepted by the MHR surface runtime. It does not prove that the body reached a biomechanically valid target pose.

## Next engineering gates

1. Bind semantic reviewer attestations to authenticated account identity and preserve immutable review history; current reviewer names remain client-supplied attestations.
2. Add action-specific semantic checks and pose-target evidence.
3. Add authenticated, runtime-measured pose telemetry so completion is not inferred from animation playback alone.
4. Keep hardware actuation disabled until independent physical safety validation exists.


## Final-frame pose evidence boundary

When an action clip reaches its final keyframe, the browser records the skeleton returned by the MHR deformation response: capture time, frame time, joint count, and root-joint transform. The execution result and plan-step detail retain a compact description of this response.

This evidence means only that the MHR runtime returned and accepted a final deformation response. It does **not** establish that WALK, SIT, STAND, WAVE, TURN, LOOK, or IDLE reached a semantically correct target pose. No action-specific target skeleton, calibrated tolerance, or independent pose verifier is configured yet. The result therefore remains explicitly marked **pose verification: unverified**. Animation completion must not be described as verified physical action completion.


## Correlated target-parameter and returned-skeleton evidence

For the final frame of a registered action clip, the browser records the action and clip ID, a stable non-cryptographic fingerprint and summary of the exact 204-value requested pose-parameter vector, and a fingerprint of the returned skeleton's joint-name/parent topology. The evidence also retains the returned joint count, root transform, frame time, and capture time. The compact evidence summary is attached to the owner-reported execution result.

These fingerprints are correlation aids, **not cryptographic integrity proofs**. The evidence correlates which parameter vector was submitted with which MHR skeleton response; it does not establish that a parameter controls a particular joint, that a target pose was reached, or that the movement is biomechanically valid. Pose verification remains **unverified** until a reviewed MHR parameter-to-joint calibration, action-specific target definitions, and calibrated tolerances are available.
