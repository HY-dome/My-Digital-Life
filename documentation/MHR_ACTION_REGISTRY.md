# MHR Action Registry Persistence

## Scope

Reviewed MHR action bindings can be restored after a page reload using the current browser's IndexedDB. The registry stores inert, versioned JSON metadata and motion keyframes; it does not store executable JavaScript, WebAssembly, or arbitrary scripts.

Records are namespaced by the signed-in account name and exact MHR model family. A registry authored for another model family is rejected by the existing runtime contract validator.

## Lifecycle

- Registering a reviewed motion clip validates its frame dimensions, duration, coefficient ranges, action binding, and active model family before attempting persistence.
- Importing a registry validates the complete document before it replaces the in-memory registry.
- Successful local writes are reported in the viewport status.
- If IndexedDB is unavailable or a quota/storage error occurs, the in-memory registration remains usable for the current session and the UI asks the operator to export a JSON backup.
- The existing JSON export/import path remains the portable backup and transfer mechanism.

## Security and evidence limits

- IndexedDB is browser-local storage. It is not synchronized to the API server, another browser, or another device, and it is not a backup against browser profile loss.
- Account-name namespacing prevents accidental cross-account reuse in the same browser profile; it is not a cryptographic security boundary. Users sharing a browser profile should use separate OS/browser profiles.
- Registry JSON is data, not executable content. Imports are bounded to 8 MiB and validated against the active runtime metadata.
- The human-review fields are an operator attestation, not a cryptographic reviewer identity or independent semantic verification.
- A valid binding proves that a clip conforms to the MHR data contract. It does not prove that WALK, SIT, STAND, WAVE, or another action label accurately describes the motion.
- Playback completion currently means the final frame was accepted by the MHR surface runtime. It does not prove that the body reached a biomechanically valid target pose.

## Next engineering gates

1. Add authenticated server-side, owner-scoped registry storage for cross-device persistence.
2. Bind reviewer identity to the authenticated account and preserve review history.
3. Add action-specific semantic checks and pose-target evidence.
4. Keep hardware actuation disabled until independent physical safety validation exists.
