from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from uuid import uuid4

app = FastAPI(title="My Digital Life API", version="0.1.0")


class LifeState(BaseModel):
    entity_id: str
    status: str = "IDLE"
    autonomy_enabled: bool = False
    revision: int = 0
    last_action: str = "IDLE"
    execution_id: str | None = None
    execution_status: str = "idle"
    execution_revision: int = 0


class Command(BaseModel):
    action: str = Field(min_length=1, max_length=32)
    parameters: dict = Field(default_factory=dict)
    request_id: str | None = Field(default=None, min_length=1, max_length=128)


class ExecutionUpdate(BaseModel):
    status: str = Field(min_length=1, max_length=16)
    revision: int = Field(ge=1)
    detail: str | None = Field(default=None, max_length=1000)


_EXECUTION_TRANSITIONS = {
    "queued": {"running", "failed", "cancelled"},
    "running": {"paused", "completed", "failed", "cancelled"},
    "paused": {"running", "failed", "cancelled"},
}


_lives: dict[str, LifeState] = {}
_ALLOWED_ACTIONS = {"IDLE", "WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK"}
_CONTROL_ACTIONS = {"PAUSE", "RESUME", "STOP"}


@app.get("/health")
def health():
    return {"status": "ok", "service": "my-digital-life-api", "version": "0.1.0"}


@app.post("/api/v1/life", response_model=LifeState)
def create_life():
    entity_id = str(uuid4())
    state = LifeState(entity_id=entity_id)
    _lives[entity_id] = state
    return state


@app.get("/api/v1/life/{entity_id}", response_model=LifeState)
def get_life(entity_id: str):
    state = _lives.get(entity_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Digital life not found")
    return state


@app.post("/api/v1/life/{entity_id}/commands", response_model=LifeState)
def send_command(entity_id: str, command: Command):
    state = _lives.get(entity_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Digital life not found")

    action = command.action.upper()
    if action not in _ALLOWED_ACTIONS | _CONTROL_ACTIONS:
        raise HTTPException(status_code=422, detail="Unsupported action")

    # Control actions are handled synchronously and do not invoke an AI model.
    if state.status == "STOPPED" and action != "STOP":
        raise HTTPException(status_code=409, detail="Life is stopped; reset is required")

    if action == "PAUSE":
        if state.status == "PAUSED":
            raise HTTPException(status_code=409, detail="Life is already paused")
        state.status = "PAUSED"
    elif action == "RESUME":
        if state.status != "PAUSED":
            raise HTTPException(status_code=409, detail="Life is not paused")
        state.status = "ACTING" if state.last_action != "IDLE" else "IDLE"
    elif action == "STOP":
        state.status = "STOPPED"
        state.autonomy_enabled = False
    else:
        if state.status in {"PAUSED", "STOPPED"}:
            raise HTTPException(status_code=409, detail="Life is paused or stopped")
        request_id = command.request_id or str(uuid4())
        state.execution_id = request_id
        state.execution_status = "queued"
        state.execution_revision = 0
        state.status = "ACTING" if action != "IDLE" else "IDLE"
        state.last_action = action

    state.revision += 1
    return state


@app.post("/api/v1/life/{entity_id}/executions/{request_id}", response_model=LifeState)
def update_execution(entity_id: str, request_id: str, update: ExecutionUpdate):
    state = _lives.get(entity_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Digital life not found")
    if state.execution_id != request_id:
        raise HTTPException(status_code=409, detail="Execution request is stale or unknown")
    if update.status not in {"queued", "running", "paused", "completed", "failed", "cancelled"}:
        raise HTTPException(status_code=422, detail="Unsupported execution status")
    if update.revision <= state.execution_revision:
        return state  # Idempotent replay of an already accepted event.
    if update.revision != state.execution_revision + 1:
        raise HTTPException(status_code=409, detail="Execution revision is out of sequence")
    allowed = _EXECUTION_TRANSITIONS.get(state.execution_status, set())
    if update.status not in allowed:
        raise HTTPException(status_code=409, detail="Invalid execution state transition")

    state.execution_status = update.status
    state.execution_revision = update.revision
    if state.status != "STOPPED":
        if update.status == "paused":
            state.status = "PAUSED"
        elif update.status == "running":
            state.status = "ACTING"
        elif update.status in {"completed", "failed", "cancelled"}:
            state.status = "IDLE"
    state.revision += 1
    return state


@app.post("/api/v1/life/{entity_id}/autonomy", response_model=LifeState)
def set_autonomy(entity_id: str, enabled: bool = False):
    state = _lives.get(entity_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Digital life not found")
    if enabled:
        raise HTTPException(status_code=403, detail="Autonomy is not enabled in this prototype")
    state.autonomy_enabled = False
    state.revision += 1
    return state


@app.post("/api/v1/life/{entity_id}/reset", response_model=LifeState)
def reset_life(entity_id: str):
    state = _lives.get(entity_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Digital life not found")
    state.status = "IDLE"
    state.autonomy_enabled = False
    state.last_action = "IDLE"
    state.execution_id = None
    state.execution_status = "idle"
    state.execution_revision = 0
    state.revision += 1
    return state
