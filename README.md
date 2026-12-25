# My Digital Life

An immersive, browser-based digital-life simulation platform: a persistent virtual character with a 3D body, cognition, memory, perception, action, and a simulated world.

> **Project status:** foundation repository. The first milestone is a working browser prototype and a safe, deterministic simulation runtime. Advanced anatomy, autonomous behavior, and high-fidelity physiology are roadmap items, not completed features.

## Principles

- **Simulation first:** all autonomous actions initially occur inside a sandboxed virtual world.
- **Human control:** autonomy is off by default; pause and emergency stop take priority over all ordinary actions.
- **Honest fidelity:** simulated physiology is illustrative and is not medical measurement or diagnosis.
- **Modular integration:** third-party body models, physics engines, speech systems, and world data are integrated through adapters after their licenses and technical compatibility are checked.
- **Reproducibility:** pinned dependencies, tests, versioned schemas, and documented builds.

## Planned architecture

| Layer | Initial technology | Responsibility |
|---|---|---|
| Web client | React, TypeScript, Vite | Control room, 3D viewport, state panels |
| 3D | Three.js | Character, objects, local scene |
| API | Python, FastAPI | Lifecycle, commands, snapshots |
| Realtime | WebSocket | State and event stream |
| Persistence | PostgreSQL, SQLAlchemy, Alembic | Life identity/state, execution history, typed memories, cognition audit records, and human review events; vector search is later |
| Cache / jobs | Redis (later milestone) | Scheduling and transient state |
| Physics | MuJoCo adapter (later milestone) | Dynamics and contact simulation |
| Global world | CesiumJS adapter (later milestone) | Earth-scale geography |

## Repository layout

```text
apps/
  web/                 React + TypeScript browser client
  api/                 FastAPI service
packages/
  shared-schemas/      Versioned cross-service contracts
  action-protocol/     Validated action protocol
  ai-adapters/         Provider-neutral model interfaces
services/
  mhr-runtime/        Optional Python 3.12+ MHR inference worker
  physics-engine/      Optional physics integration
  speech-service/      Optional speech integration
database/
  migrations/
deployment/
  docker/
documentation/
  architecture/
  decisions/
  operations/
compliance/
  model-attribution/
  data-attribution/
tests/
```

## Quick start

Start the local stack by copying `.env.example` to `.env`, setting a strong `POSTGRES_PASSWORD`, matching it in `DATABASE_URL`, and generating a unique `API_AUTH_TOKEN` of at least 32 characters (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). Then run `docker compose up --build` from the repository root and open `http://127.0.0.1:8080`. The default port binding is localhost-only. The API requires a bearer token for life/data routes (account login and bootstrap registration are the only unauthenticated routes); the browser now supports individual account login and bootstrap-authorized account creation. Passwords are stored as scrypt hashes; account access tokens expire after eight hours and are kept in page memory only. Life entities created by an account are scoped to that owner. The deployment bootstrap token remains a privileged shared credential; keep it secret. The optional MHR inference worker requires separately obtained, license-compliant assets; start it with `docker compose --env-file .env.example --profile mhr up --build` after placing the expected files under `runtime-assets/mhr/assets/`. See [MHR Runtime Service](documentation/MHR_RUNTIME_SERVICE.md) for the isolated CPU inference worker, [Container Deployment](documentation/CONTAINER_DEPLOYMENT.md) for the Compose stack, [Development](documentation/DEVELOPMENT.md) for local setup and test commands, [Roadmap](documentation/ROADMAP.md) for milestone boundaries, [Human Model Selection](documentation/HUMAN_MODEL_SELECTION.md) for the model decision, and [MHR Export Workbench](documentation/MHR_EXPORT_WORKBENCH.md) for the export procedure.

## Safety

- Autonomy defaults to disabled.
- Commands pass through validation before execution.
- `PAUSE` and `STOP` are control-plane operations and must not depend on an AI model response.
- No real-world device control is included in the initial scope.
- Do not put API keys, passwords, tokens, or personal credentials in Git.

## Licensing and third-party assets

No blanket license is granted to third-party models, weights, datasets, maps, sounds, or 3D assets by this repository. Their licenses must be reviewed individually before download, redistribution, or bundling. See [Third-party notices](THIRD_PARTY_NOTICES.md) and [Asset attribution](ASSET_ATTRIBUTION.md).

## Current milestone

The API persistence, memory, and cognitive data foundations are implemented in `develop` but await a functioning CI runner for verification. PostgreSQL stores life identity/state, execution history, and typed memory records through SQLAlchemy and Alembic; SQLite is the local/test backend. Memory supports episodic, semantic, procedural, and autobiographical records, working/short-term/long-term tiers, expiry, recall tracking, archiving, and automatic episodic capture of terminal action outcomes. Terminal action outcomes automatically become short-term episodic memories. Persistent goals, approval-gated draft plans, auditable motivational drive profiles, and a deterministic drive-aware goal recommender are available. The recommender is advisory only; automatic drive dynamics, model-based reasoning, and plan execution remain unimplemented. AI-based memory interpretation, consolidation, embeddings, integrated model-based reasoning, authenticated review access, autonomous multi-agent orchestration, perception, physics, and autonomous life loops remain under development. The internal cognition pipeline now records proposals and one-time human review decisions; review is not exposed over HTTP and approval does not execute actions. See [Multimodal Perception Intake](documentation/MULTIMODAL_PERCEPTION.md) for the current consented image-upload boundary and retention policy. See [Memory System](documentation/MEMORY_SYSTEM.md), [Cognitive Core](documentation/COGNITIVE_CORE.md), [Motivational Drives](documentation/MOTIVATION_DRIVES.md), and [AI Model Routing](documentation/AI_MODEL_ROUTING.md) and [Cognitive Agents](documentation/COGNITIVE_AGENTS.md). See [CHANGELOG](CHANGELOG.md), [Roadmap](documentation/ROADMAP.md), and [Build information](BUILD_INFO.md).


### Native MHR browser viewport

The primary browser viewport now uses the native MHR LOD 1 mesh path. It expects the optional MHR runtime service at `http://127.0.0.1:8892` by default; set `VITE_MHR_API_URL` at web build time to override it. The viewport fetches topology, performs one neutral inference, and displays the evaluated MHR surface. Install the separately licensed runtime assets and start the Compose `mhr` profile before expecting a real model to appear. This first integration is a static neutral-pose preview; continuous motion and AI control are still under development.


The browser viewport also loads the official MHR v1.x semantic face-expression names from `GET /api/v1/metadata`. Select one of the 72 facial controls, adjust its coefficient in the documented [-1, 1] range, and apply it to request a new evaluated surface. This is a manual one-shot expression preview, not yet speech-driven or continuous facial animation.


When the optional MHR assets are installed, the runtime also exposes all 204 asset-derived pose parameter names, limits, anatomical categories and affected-joint lists. The viewport provides an explicit one-parameter pose editor alongside the facial-expression editor. These controls issue one inference per Apply action and preserve the other parameter group; they do not create semantic actions automatically; reviewed clips can be registered separately through the action-binding workflow.


The native MHR viewport now includes a 45-coefficient identity/body-shape editor in addition to the 204-dimensional pose parameter editor and 72 semantic facial-expression controls. Identity values use the official [-3, 3] range and are latent shape coefficients, not direct anatomical measurements. Applying one parameter group preserves the other two.




A validated MHR keyframe timeline is now integrated into the native browser viewport. Capture the current identity/pose/expression values at selected times, then PLAY, PAUSE or STOP the clip. Playback validates against active model metadata and drops late frames rather than building an inference queue. It is a low-level manual keyframe editor, not a library of pre-authored semantic actions; actual movement quality requires separately installed MHR assets and visual validation.



Motion timeline editing now includes a timestamp-ordered keyframe strip, keyframe selection, deletion (the required time-zero start keyframe is protected), and JSON import/export. The portable format is versioned as `mhr-motion-clip/v1` and records the MHR model family plus the 45/204/72 coefficient layout. Imports are capped at 8 MiB and validated against the active MHR metadata before replacing the current clip; malformed data, model mismatches, invalid ranges and unbounded pose edits are rejected. JSON clips contain parameters only, never model weights or licensed mesh assets.


Clip compatibility checks also compare the active identity range and ordered pose parameter names, preventing accidental playback against a different parameter mapping with the same vector dimensions. Timeline editing is locked while an import is being validated.


Motion clip interchange additionally fingerprints all 72 ordered facial expression names, so both pose and facial semantic mappings must match the active runtime before a clip can be imported.


Semantic action bindings are now connected to the browser viewport through a request-ID-based execution bridge. A user can register a captured clip under an action label only after entering an explicit human semantic-review record; the clip is validated against the active MHR model metadata before it can be played from the command console. Execution reports queued, running, paused, completed, failed, and cancelled states. The active registry is session-only, but versioned JSON export/import provides a model-family-checked backup and transfer path. No pre-authored semantic action library is shipped, and human review metadata is a curator attestation rather than automated proof of semantic correctness. See [MHR Action Bindings](documentation/MHR_ACTION_BINDINGS.md).


The command console now includes explicit-start browser voice input, typed-command fallback and optional spoken acknowledgements. The initial vocabulary is intentionally allowlisted (IDLE/WALK/TURN/SIT/STAND/WAVE/LOOK/PAUSE/STOP); unknown phrases are not executed. This is a deterministic command adapter, not conversational AI. Browser speech recognition may rely on a vendor service and is not guaranteed to run offline. See [Voice Control](documentation/VOICE_CONTROL.md) for supported phrases, privacy boundaries and limitations.


## Local deployment security

The default Compose port publishing is loopback-only: the web UI is bound to `127.0.0.1:${WEB_PORT:-8080}`, while the API, MHR runtime, PostgreSQL and Redis are also bound only to localhost. The web UI now has individual account login and bootstrap-authorized registration, but account security is not yet production-complete (individual server-side logout revocation exists, but no rate limiting, password reset, email verification, MFA, bulk revocation, or expired-session cleanup). Do not expose the web port directly to the public internet or change the bind address to `0.0.0.0`; keep access local/VPN-only until HTTPS and a production security review are complete. For remote access during development, use a private VPN or SSH tunnel rather than publishing unauthenticated services.


## Cognitive memory and retrieval foundations

The cognition pipeline now has a conservative evidence-grounded memory consolidation path. Repeated identical episodic observations can become pending semantic-memory candidates with exact source IDs; they are not treated as facts until the owning account reviews them. An internal owner-review service can approve or reject each candidate once. Approval revalidates source records and creates a long-term semantic memory with provenance in the same transaction. No public review endpoint is exposed.

The retrieval layer supports lexical fallback and optional hybrid ranking from explicitly supplied embeddings. OpenAI-compatible embeddings and mock providers implement a provider-neutral contract; the embedding indexer is invoked explicitly and does not run automatically in the normal cognition cycle. Memory text is sent to an external embedding service only when a caller explicitly supplies that provider. The initial vector store uses bounded JSON vectors, not pgvector; large-scale vector search remains future work. See [Memory Consolidation](documentation/MEMORY_CONSOLIDATION.md).
