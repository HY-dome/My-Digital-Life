# Development setup

## Prerequisites

- Node.js 20 or newer and npm
- Python 3.11 or newer
- Git
- Docker Desktop with Docker Compose (recommended for the complete local stack)

## Recommended: Docker Compose

From the repository root:

```bash
docker compose --env-file .env.example config --quiet
docker compose --env-file .env.example up --build
```

Open the web interface at `http://127.0.0.1:8080`. The default Compose binding is loopback-only. The API health route is available through the web proxy at `http://127.0.0.1:8080/health`.

The API waits for PostgreSQL health, then runs Alembic migrations before starting FastAPI. PostgreSQL stores life identity/state and append-only execution events. The optional MHR inference service is isolated behind the `mhr` profile. It requires separately obtained, license-compliant MHR LOD 1 runtime assets in `runtime-assets/mhr/assets/` (including the expected `rig.npz` and `lod1.npz` files):

```bash
docker compose --env-file .env.example --profile mhr up --build
```

Copy `.env.example` to `.env` and change both `POSTGRES_PASSWORD` and the matching password embedded in `DATABASE_URL` before using a persistent development environment. Never commit `.env`. Do not expose these unauthenticated prototype services directly to the public internet.

## API development without Docker

From the repository root:

```bash
cd apps/api
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Health check: `http://localhost:8000/health`.

Without `DATABASE_URL`, the API uses a local SQLite database at `apps/api/digital_life.db`; SQLite tables are initialized automatically for local development and tests. For PostgreSQL, set `DATABASE_URL` and apply migrations before starting the API:

```bash
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Run API tests:

```bash
cd apps/api
pytest -vv
```

## Database migrations

Migration scripts live in `apps/api/migrations/versions/`. Create a new migration after changing SQLAlchemy models:

```bash
cd apps/api
alembic revision --autogenerate -m "describe schema change"
alembic upgrade head
```

Check the deployed schema version with `alembic current`; inspect pending migrations with `alembic history`. PostgreSQL schema changes are migration-driven; do not use `Base.metadata.create_all` as a substitute for production migrations. Execution events are retained as an append-only history and are not removed when a life is reset.

## Web client development

In a second terminal:

```bash
cd apps/web
npm install
npm run test
npm run build
npm run dev
```

Open `http://localhost:5173`. The Vite development server proxies API requests to `http://localhost:8000`.

## MHR runtime development

The canonical ASGI entry point is `services/mhr-runtime/app.py`; its container starts `uvicorn app:app`. The lightweight contract tests can be run in the runtime directory after installing the declared requirements and CPU PyTorch dependency:

```bash
cd services/mhr-runtime
python -m unittest discover -s tests -p "test_*.py" -v
```

The runtime unit tests use a deterministic fake model for contract validation. They do not establish compatibility with real MHR assets. Real asset loading, visual anatomy review, pose evaluation, and export must be verified separately using assets obtained under their applicable license.

## Current implementation boundaries

- PostgreSQL now persists digital-life identity/state and execution event history through SQLAlchemy 2.x and Alembic. The API no longer stores life records in a process-local dictionary.
- Redis is present in Compose but is not yet integrated into application caching, queues, or scheduling.
- The browser has a native MHR LOD 1 surface integration, parameter editors for 45 identity, 204 pose, and 72 facial-expression coefficients, a keyframe timeline, and reviewed action-binding workflow. A real rendered person requires the separately installed MHR assets and runtime service.
- The MHR action registry is session-scoped; JSON import/export is the current backup mechanism.
- Only one action execution may be active per life entity; overlapping action requests are rejected.
- WebSocket event streaming is not implemented; the web client currently polls lifecycle state.
- Voice input is an allowlisted browser command adapter, not conversational speech understanding.
- Durable memory records now support episodic, semantic, procedural, and autobiographical types; working/short-term/long-term tiers; 6-hour/30-day default expiry for working/short-term records; importance/confidence; text filtering; recall tracking; archive status; and automatic episodic capture of terminal action outcomes. Automatic memory formation, consolidation, embeddings/vector search, memory decay, and cognitive use remain roadmap work. See [Memory System](MEMORY_SYSTEM.md).
- Persistent goals, approval-gated draft plans, and bounded motivational drive profiles are modeled. Goal selection, automatic drive dynamics, autonomous reasoning, plan approval UI, and plan execution are not implemented. See [Cognitive Core](COGNITIVE_CORE.md) and [Motivational Drives](MOTIVATION_DRIVES.md).
- Provider-neutral AI contracts, mock provider, OpenAI-compatible adapter, and explicit task router are implemented as an internal foundation. No live model endpoint, configured external provider, or autonomous agent integration exists yet; see [AI Model Routing](AI_MODEL_ROUTING.md).\n- Multi-agent cognition, visual/audio scene understanding, physics, and autonomous life loops remain roadmap work.
- Autonomy is disabled by default and the API intentionally refuses activation in this prototype.
- No real-world device control is included.
