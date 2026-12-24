# Development setup

## Prerequisites

- Node.js 20 or newer and npm
- Python 3.11 or newer
- Git

## API

From the repository root:

```bash
cd apps/api
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Health check: `http://localhost:8000/health`

Run API tests:

```bash
cd apps/api
pytest
```

## Web client

In a second terminal:

```bash
cd apps/web
npm install
npm run dev
```

Open `http://localhost:5173`. The Vite development server proxies API requests to `http://localhost:8000`.

## Current limitations

- The viewport currently uses a clearly labeled visual placeholder, not a rigged anatomical 3D human.
- The API lifecycle store is in-memory and resets when the server restarts.
- WebSocket, database persistence, physics, speech, and AI model adapters are not implemented yet.
- The autonomy endpoint intentionally refuses activation in this prototype.
