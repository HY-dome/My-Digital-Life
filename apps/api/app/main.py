from uuid import uuid4
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from .database import Base, SessionLocal, engine
from .models import ExecutionEvent, LifeRecord, MemoryRecord, utc_now


# SQLite is the lightweight local/test backend. PostgreSQL schema changes are
# applied explicitly by Alembic before the API process starts.
if engine.dialect.name == "sqlite":
    Base.metadata.create_all(bind=engine)

app = FastAPI(title="My Digital Life API", version="0.2.0")


class LifeState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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



class MemoryCreate(BaseModel):
    memory_type: Literal["episodic", "semantic", "procedural", "autobiographical"]
    memory_tier: Literal["working", "short_term", "long_term"] = "long_term"
    content: str = Field(min_length=1, max_length=8000)
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: str = Field(default="user_or_agent", min_length=1, max_length=128)
    occurred_at: datetime | None = None
    expires_at: datetime | None = None
    context: dict = Field(default_factory=dict)

    @field_validator("occurred_at", "expires_at")
    @classmethod
    def require_timezone_aware_datetime(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Memory timestamps must include a timezone")
        return value


class MemoryState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    memory_id: str
    entity_id: str
    memory_type: str
    memory_tier: str
    content: str
    importance: float
    confidence: float
    source: str
    occurred_at: datetime | None
    expires_at: datetime | None
    context: dict
    is_archived: bool
    recall_count: int
    last_recalled_at: datetime | None
    created_at: datetime


class ExecutionUpdate(BaseModel):
    status: str = Field(min_length=1, max_length=16)
    revision: int = Field(ge=1)
    detail: str | None = Field(default=None, max_length=1000)


_EXECUTION_TRANSITIONS = {
    "queued": {"running", "failed", "cancelled"},
    "running": {"paused", "completed", "failed", "cancelled"},
    "paused": {"running", "failed", "cancelled"},
}

_ALLOWED_ACTIONS = {"IDLE", "WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK"}
_CONTROL_ACTIONS = {"PAUSE", "RESUME", "STOP"}


def _get_life(db, entity_id: str, *, lock: bool = False) -> LifeRecord:
    statement = select(LifeRecord).where(LifeRecord.entity_id == entity_id)
    if lock:
        statement = statement.with_for_update()
    state = db.scalar(statement)
    if state is None:
        raise HTTPException(status_code=404, detail="Digital life not found")
    return state


def _snapshot(state: LifeRecord) -> LifeState:
    return LifeState.model_validate(state)


@app.get("/health")
def health():
    return {"status": "ok", "service": "my-digital-life-api", "version": "0.2.0"}


@app.post("/api/v1/life", response_model=LifeState)
def create_life():
    with SessionLocal() as db:
        state = LifeRecord(entity_id=str(uuid4()))
        db.add(state)
        db.commit()
        db.refresh(state)
        return _snapshot(state)


@app.get("/api/v1/life/{entity_id}", response_model=LifeState)
def get_life(entity_id: str):
    with SessionLocal() as db:
        return _snapshot(_get_life(db, entity_id))


@app.post("/api/v1/life/{entity_id}/commands", response_model=LifeState)
def send_command(entity_id: str, command: Command):
    action = command.action.upper()
    if action not in _ALLOWED_ACTIONS | _CONTROL_ACTIONS:
        raise HTTPException(status_code=422, detail="Unsupported action")

    with SessionLocal() as db:
        state = _get_life(db, entity_id, lock=True)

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
            if state.execution_status in {"queued", "running", "paused"}:
                raise HTTPException(status_code=409, detail="An execution is already active")
            request_id = command.request_id or str(uuid4())
            reused_request = db.scalar(select(ExecutionEvent).where(
                ExecutionEvent.entity_id == entity_id,
                ExecutionEvent.execution_id == request_id,
            ))
            if reused_request is not None:
                raise HTTPException(status_code=409, detail="Execution request ID has already been used")
            state.execution_id = request_id
            state.execution_status = "queued"
            state.execution_revision = 0
            state.status = "ACTING" if action != "IDLE" else "IDLE"
            state.last_action = action
            db.add(ExecutionEvent(
                entity_id=entity_id,
                execution_id=request_id,
                revision=0,
                status="queued",
            ))

        state.revision += 1
        state.updated_at = utc_now()
        db.commit()
        db.refresh(state)
        return _snapshot(state)


@app.post("/api/v1/life/{entity_id}/executions/{request_id}", response_model=LifeState)
def update_execution(entity_id: str, request_id: str, update: ExecutionUpdate):
    valid_statuses = {"queued", "running", "paused", "completed", "failed", "cancelled"}
    if update.status not in valid_statuses:
        raise HTTPException(status_code=422, detail="Unsupported execution status")

    with SessionLocal() as db:
        state = _get_life(db, entity_id, lock=True)
        if state.execution_id != request_id:
            raise HTTPException(status_code=409, detail="Execution request is stale or unknown")
        if update.revision <= state.execution_revision:
            return _snapshot(state)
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
            elif update.status in {"completed", "failed", "cancelled"} and state.last_action != "IDLE":
                state.status = "IDLE"

        state.revision += 1
        state.updated_at = utc_now()
        db.add(ExecutionEvent(
            entity_id=entity_id,
            execution_id=request_id,
            revision=update.revision,
            status=update.status,
            detail=update.detail,
        ))
        if update.status in {"completed", "failed", "cancelled"} and state.last_action != "IDLE":
            event_time = utc_now()
            memory_importance = 0.55 if update.status == "failed" else 0.35
            db.add(MemoryRecord(
                memory_id=str(uuid4()),
                entity_id=entity_id,
                memory_type="episodic",
                memory_tier="short_term",
                content=f"Action {state.last_action} {update.status}.",
                importance=memory_importance,
                confidence=1.0,
                source="action_execution",
                occurred_at=event_time,
                expires_at=event_time + timedelta(days=30),
                context={
                    "action": state.last_action,
                    "execution_id": request_id,
                    "status": update.status,
                    "revision": update.revision,
                    "detail": update.detail,
                },
            ))
        db.commit()
        db.refresh(state)
        return _snapshot(state)


@app.post("/api/v1/life/{entity_id}/autonomy", response_model=LifeState)
def set_autonomy(entity_id: str, enabled: bool = False):
    with SessionLocal() as db:
        state = _get_life(db, entity_id, lock=True)
        if enabled:
            raise HTTPException(status_code=403, detail="Autonomy is not enabled in this prototype")
        state.autonomy_enabled = False
        state.revision += 1
        state.updated_at = utc_now()
        db.commit()
        db.refresh(state)
        return _snapshot(state)


@app.post("/api/v1/life/{entity_id}/reset", response_model=LifeState)
def reset_life(entity_id: str):
    with SessionLocal() as db:
        state = _get_life(db, entity_id, lock=True)
        state.status = "IDLE"
        state.autonomy_enabled = False
        state.last_action = "IDLE"
        state.execution_id = None
        state.execution_status = "idle"
        state.execution_revision = 0
        state.revision += 1
        state.updated_at = utc_now()
        db.commit()
        db.refresh(state)
        return _snapshot(state)



@app.post("/api/v1/life/{entity_id}/memories", response_model=MemoryState)
def create_memory(entity_id: str, memory: MemoryCreate):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        values = memory.model_dump()
        now = utc_now()
        if values["memory_type"] == "episodic" and values["occurred_at"] is None:
            values["occurred_at"] = now
        if values["expires_at"] is None:
            if values["memory_tier"] == "working":
                values["expires_at"] = now + timedelta(hours=6)
            elif values["memory_tier"] == "short_term":
                values["expires_at"] = now + timedelta(days=30)
        if values["expires_at"] and values["occurred_at"] and values["expires_at"] <= values["occurred_at"]:
            raise HTTPException(status_code=422, detail="Memory expiry must be later than its occurrence time")
        record = MemoryRecord(
            memory_id=str(uuid4()),
            entity_id=entity_id,
            **values,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return MemoryState.model_validate(record)


@app.get("/api/v1/life/{entity_id}/memories", response_model=list[MemoryState])
def list_memories(
    entity_id: str,
    memory_type: Literal["episodic", "semantic", "procedural", "autobiographical"] | None = None,
    memory_tier: Literal["working", "short_term", "long_term"] | None = None,
    query: str | None = Query(default=None, min_length=1, max_length=200),
    include_archived: bool = False,
    limit: int = Query(default=50, ge=1, le=100),
):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        statement = select(MemoryRecord).where(MemoryRecord.entity_id == entity_id)
        if memory_type:
            statement = statement.where(MemoryRecord.memory_type == memory_type)
        if memory_tier:
            statement = statement.where(MemoryRecord.memory_tier == memory_tier)
        if query:
            statement = statement.where(MemoryRecord.content.contains(query, autoescape=True))
        if not include_archived:
            statement = statement.where(MemoryRecord.is_archived.is_(False))
        now = datetime.now(timezone.utc)
        statement = statement.where(
            (MemoryRecord.expires_at.is_(None)) | (MemoryRecord.expires_at > now)
        )
        statement = statement.order_by(
            MemoryRecord.importance.desc(),
            MemoryRecord.created_at.desc(),
        ).limit(limit)
        records = db.scalars(statement).all()
        return [MemoryState.model_validate(record) for record in records]


@app.post("/api/v1/life/{entity_id}/memories/{memory_id}/recall", response_model=MemoryState)
def recall_memory(entity_id: str, memory_id: str):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        record = db.scalar(select(MemoryRecord).where(
            MemoryRecord.memory_id == memory_id,
            MemoryRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Memory not found")
        if record.is_archived:
            raise HTTPException(status_code=409, detail="Archived memory cannot be recalled")
        record.recall_count += 1
        record.last_recalled_at = utc_now()
        db.commit()
        db.refresh(record)
        return MemoryState.model_validate(record)


@app.post("/api/v1/life/{entity_id}/memories/{memory_id}/archive", response_model=MemoryState)
def archive_memory(entity_id: str, memory_id: str):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        record = db.scalar(select(MemoryRecord).where(
            MemoryRecord.memory_id == memory_id,
            MemoryRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Memory not found")
        record.is_archived = True
        db.commit()
        db.refresh(record)
        return MemoryState.model_validate(record)
