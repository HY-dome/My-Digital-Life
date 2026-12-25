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

The optional MHR inference service is isolated behind the `mhr` profile. It requires separately obtained, license-compliant MHR LOD 1 runtime assets in `runtime-assets/mhr/assets/` (including the expected `rig.npz` and `lod1.npz` files):

```bash
docker compose --env-file .env.example --profile mhr up --build
```

Do not expose these unauthenticated prototype services directly to the public internet.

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

Run API tests:

```bash
cd apps/api
pytest -vv
```

The current lifecycle API stores life state in process memory. Restarting the API loses created entities and their state; PostgreSQL and Redis are present in Compose but are not yet integrated into application persistence or job processing.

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

- The browser has a native MHR LOD 1 surface integration, parameter editors for 45 identity, 204 pose, and 72 facial-expression coefficients, a keyframe timeline, and reviewed action-binding workflow. A real rendered person requires the separately installed MHR assets and runtime service.
- The MHR action registry is session-scoped; JSON import/export is the current backup mechanism.
- The lifecycle API is in-memory; database persistence and schema migrations are not implemented.
- WebSocket event streaming is not implemented; the web client currently polls lifecycle state.
- Voice input is an allowlisted browser command adapter, not conversational speech understanding.
- AI model orchestration, multi-agent cognition, durable memory, visual/audio scene understanding, physics, and autonomous life loops remain roadmap work.
- Autonomy is disabled by default and the API intentionally refuses activation in this prototype.
- No real-world device control is included.
