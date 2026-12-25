# Owner-Scoped MHR Action Registry API

The browser can synchronize reviewed MHR action registries to the API so the same digital-life entity can restore its registry from another authenticated browser or device.

## Endpoints

- `GET /api/v1/life/{entity_id}/action-registries?model_family={model_family}`
  - Requires a valid signed-in owner session.
  - Returns the versioned JSON document, current optimistic revision, and audit timestamps.
- `PUT /api/v1/life/{entity_id}/action-registries`
  - Requires the owning account, not the bootstrap/admin bearer token.
  - Body: `{ "document": "<serialized registry JSON>", "expected_revision": 0 }`.
  - Use revision 0 to create a registry. Every successful update increments the revision.
  - A stale revision returns HTTP 409; clients must reload and reconcile rather than overwrite silently.

## Server-side validation and storage

The API accepts only the inert `mhr-action-registry` version 1 document. It validates the model-family identity, supported action names, review metadata, clip version and duration, keyframe count and monotonic timestamps, and exact 45/204/72 coefficient vector lengths. Values must be finite; face-expression coefficients must remain in [-1, 1]. The document is limited to 8 MiB.

The server stores the JSON document as data. It does not evaluate, execute, or dispatch uploaded scripts. One registry is stored per life entity and exact model-family string. Database uniqueness and optimistic revisions prevent accidental duplicate records and lost concurrent updates.

## Trust boundaries

- Owner authentication proves which account may read or update the registry; it does not prove that the human-review name is a verified legal identity.
- Human-review metadata is an attestation supplied by the client. It is not cryptographically signed or independently adjudicated.
- Structural validation does not establish that a clip's motion semantically matches its action label.
- Runtime playback completion remains evidence that the final coefficient frame was accepted by the MHR surface, not proof of a physically correct pose.
- This API is for simulated MHR assets only. It does not enable hardware actuators or autonomous physical movement.

## Client behavior

The viewport prefers the owner-scoped cloud registry. If no cloud record exists, it restores the browser-local IndexedDB copy and attempts an initial cloud sync. If cloud access fails, the local copy remains available and the viewport reports the sync limitation. The downloadable JSON export remains the portable backup path.
