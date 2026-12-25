# Multimodal Perception Intake

## Current implementation boundary

The API accepts **consented still images and short audio clips**. OpenAI-compatible vision and transcription-backed audio adapters are available when explicitly configured. Capture, upload, and model analysis remain separate user actions. The browser's camera/microphone controls remain user-initiated; capture and upload do not invoke a model until the user separately requests analysis.

## Image upload

`POST /api/v1/life/{entity_id}/media` accepts multipart form data:

- `file`: image bytes.
- `source`: caller-provided capture source (1–116 characters).
- `captured_at`: ISO-8601 timestamp with timezone.
- `consent_granted`: must be `true`.

The request must include a bounded `Content-Length`. The total request is capped at 8 MiB plus multipart overhead, and the file itself is read in bounded chunks with an 8 MiB maximum. The client MIME type and filename are not trusted. Pillow decodes and verifies the actual image; accepted formats are JPEG, PNG, and WebP, with a 40-megapixel ceiling.

The life entity is checked before the file is retained. Uploads are stored in a process-local in-memory registry, scoped to the life entity, limited to eight active items per entity, and expire after 60 seconds. No media bytes are written to SQL, episodic memory, or long-term storage. The upload response contains an opaque `media_ref` and explicitly reports the retention boundary. The browser exposes a separate **主动上传图像** action; camera capture alone remains local. Clearing an uploaded capture sends `DELETE /api/v1/life/{entity_id}/media/{media_ref}` to revoke it early. Otherwise it expires automatically.

## Audio upload and validation

`POST /api/v1/life/{entity_id}/media/audio` accepts a user-consented audio file. The browser records locally, then converts the recording to mono, 16 kHz, signed 16-bit PCM WAV before upload. The server does not trust the filename or client MIME type: it parses the WAV container and verifies PCM encoding, channel count, sample width, sample rate, actual frame data, and duration. Clips longer than 10 seconds, empty/truncated files, non-PCM WAV, and unsupported formats are rejected. The multipart request is subject to the same bounded Content-Length and 8 MiB server-side limit; the browser also applies a 5 MiB limit.

Validated audio uses the same process-local, entity-scoped, eight-item, 60-second temporary registry as images. Raw audio is not written to SQL or long-term memory. The existing `POST /api/v1/life/{entity_id}/media/{media_ref}/perceive` endpoint detects the stored modality, consumes the reference once, and records findings as unverified episodic evidence. Clearing a capture revokes its temporary reference.

## Audio provider configuration

An OpenAI-compatible provider may explicitly declare `modalities: ["text", "audio"]`. Its audio adapter sends the WAV to `/audio/transcriptions`, then sends the resulting transcript to `/chat/completions` for structured findings. The optional `audio_transcription_model` provider setting selects the transcription model; if omitted, the configured perception model is used for both requests. The configured analysis model must support chat completions with JSON response mode. The endpoint must support both routes; vendor compatibility must be verified before production use.

Example:

```json
{
  "audio": {
    "type": "openai_compatible",
    "base_url": "https://models.example/v1",
    "api_key_env": "AUDIO_API_KEY",
    "modalities": ["text", "audio"],
    "audio_transcription_model": "whisper-1"
  }
}
```

Keep the image route as `{"perception":"vision"}` and add the modality-specific route `{"perception:audio":"audio"}` in the same `AI_TASK_ROUTES_JSON` object. Configure `AI_AGENT_MODELS_JSON={"perception":"your-chat-analysis-model"}` for the shared analysis model name. The router prefers `perception:image` or `perception:audio` when a modality-specific route exists, then falls back to `perception`. Audio is transmitted to the configured remote provider only after the user explicitly requests analysis. Transcription errors remain possible; transcript-derived findings are never verified facts.

## Vision analysis and memory

After upload, the user must separately select **分析媒体并写入记忆**, which calls `POST /api/v1/life/{entity_id}/media/{media_ref}/perceive`. The API consumes the reference once, checks the configured `perception` task route and declared image capability, and passes the bytes transiently to the provider adapter. The OpenAI-compatible adapter uses a chat-completions image payload and requests structured JSON findings. It is enabled only when the provider configuration explicitly declares `modalities: ["text", "image"]`; the default remains text-only.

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

- Speaker diarization, acoustic scene classification, and emotion/prosody analysis.
- Malware scanning and a dedicated content-safety pipeline.
- Per-user network-level rate limiting and distributed quotas.

The provider router defaults to text-only capabilities and rejects unsupported modalities. Do not configure a text-only provider as a vision provider or treat an upload as a model observation. The current vision adapter requires a provider endpoint that supports chat-completions image payloads and JSON response mode; compatibility with a particular vendor/model must be verified separately.
