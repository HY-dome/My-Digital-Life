# Multimodal Perception Intake

## Current implementation boundary

The API accepts **consented still images**. A real OpenAI-compatible chat-completions vision adapter is now available when explicitly configured; audio upload and audio-provider execution remain unimplemented. The browser's camera/microphone controls remain user-initiated; capture and upload do not invoke a model until the user separately requests analysis.

## Image upload

`POST /api/v1/life/{entity_id}/media` accepts multipart form data:

- `file`: image bytes.
- `source`: caller-provided capture source (1–116 characters).
- `captured_at`: ISO-8601 timestamp with timezone.
- `consent_granted`: must be `true`.

The request must include a bounded `Content-Length`. The total request is capped at 8 MiB plus multipart overhead, and the file itself is read in bounded chunks with an 8 MiB maximum. The client MIME type and filename are not trusted. Pillow decodes and verifies the actual image; accepted formats are JPEG, PNG, and WebP, with a 40-megapixel ceiling.

The life entity is checked before the file is retained. Uploads are stored in a process-local in-memory registry, scoped to the life entity, limited to eight active items per entity, and expire after 60 seconds. No media bytes are written to SQL, episodic memory, or long-term storage. The upload response contains an opaque `media_ref` and explicitly reports the retention boundary. The browser exposes a separate **主动上传图像** action; camera capture alone remains local. Clearing an uploaded capture sends `DELETE /api/v1/life/{entity_id}/media/{media_ref}` to revoke it early. Otherwise it expires automatically.

## Vision analysis and memory

After upload, the user must separately select **分析图像并写入记忆**, which calls `POST /api/v1/life/{entity_id}/media/{media_ref}/perceive`. The API consumes the reference once, checks the configured `perception` task route and declared image capability, and passes the bytes transiently to the provider adapter. The OpenAI-compatible adapter uses a chat-completions image payload and requests structured JSON findings. It is enabled only when the provider configuration explicitly declares `modalities: ["text", "image"]`; the default remains text-only.

Example server-side provider configuration:

```json
{
  "vision": {
    "type": "openai_compatible",
    "base_url": "https://models.example/v1",
    "api_key_env": "VISION_API_KEY",
    "modalities": ["text", "image"]
  }
}
```

Set `AI_TASK_ROUTES_JSON={"perception":"vision"}` and include `{"perception":"your-vision-model"}` in `AI_AGENT_MODELS_JSON`. The endpoint persists each finding as episodic memory with provider, model, media reference, capture source/time, confidence, uncertainty, finding kind, and evidence status. Raw image bytes are never persisted by this application. When a remote provider is configured, the image bytes are transmitted to that provider over HTTPS for analysis; configure only a provider whose data handling and retention terms you accept. Neither an observation nor an inference is promoted to a verified fact. A failed provider call consumes the one-shot media reference; upload the image again to retry.

## Deployment constraint

The temporary registry is process-local. Run one API worker until a shared ephemeral store with equivalent TTL, owner scoping, and deletion guarantees is implemented. A multi-worker deployment may route the later perception request to a different worker and therefore cannot reliably resolve the reference.

## Not yet available

- Audio upload, trusted duration decoding, and speech/audio perception.
- Malware scanning and a dedicated content-safety pipeline.
- Per-user network-level rate limiting and distributed quotas.

The provider router defaults to text-only capabilities and rejects unsupported modalities. Do not configure a text-only provider as a vision provider or treat an upload as a model observation. The current vision adapter requires a provider endpoint that supports chat-completions image payloads and JSON response mode; compatibility with a particular vendor/model must be verified separately.
