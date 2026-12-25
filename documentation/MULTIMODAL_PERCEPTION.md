# Multimodal Perception Intake

## Current implementation boundary

The API currently accepts **consented still images only**. Audio upload and real vision/audio provider execution are not implemented yet. The browser's camera/microphone controls remain user-initiated; this endpoint does not start a device or invoke a model by itself.

## Image upload

`POST /api/v1/life/{entity_id}/media` accepts multipart form data:

- `file`: image bytes.
- `source`: caller-provided capture source (1–116 characters).
- `captured_at`: ISO-8601 timestamp with timezone.
- `consent_granted`: must be `true`.

The request must include a bounded `Content-Length`. The total request is capped at 8 MiB plus multipart overhead, and the file itself is read in bounded chunks with an 8 MiB maximum. The client MIME type and filename are not trusted. Pillow decodes and verifies the actual image; accepted formats are JPEG, PNG, and WebP, with a 40-megapixel ceiling.

The life entity is checked before the file is retained. Uploads are stored in a process-local in-memory registry, scoped to the life entity, limited to eight active items per entity, and expire after 60 seconds. No media bytes are written to SQL, episodic memory, or long-term storage. The upload response contains an opaque `media_ref` and explicitly reports the retention boundary. The browser exposes a separate **主动上传图像** action; camera capture alone remains local. Clearing an uploaded capture sends `DELETE /api/v1/life/{entity_id}/media/{media_ref}` to revoke it early. Otherwise it expires automatically.

## Deployment constraint

The temporary registry is process-local. Run one API worker until a shared ephemeral store with equivalent TTL, owner scoping, and deletion guarantees is implemented. A multi-worker deployment may route the later perception request to a different worker and therefore cannot reliably resolve the reference.

## Not yet available

- Audio upload, trusted duration decoding, and speech/audio perception.
- A real image-capable model provider adapter.
- A media-reference consumption/perception endpoint.
- Malware scanning and a dedicated content-safety pipeline.
- Per-user network-level rate limiting and distributed quotas.

The existing provider router defaults to text-only capabilities and rejects unsupported modalities. Do not configure a text-only provider as a vision provider or treat an upload as a model observation. A future perception result must preserve provider/model provenance and distinguish unverified observations from model inferences before any observation is considered for memory.
