from uuid import uuid4
import base64
import hashlib
import json
import math
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from .database import Base, SessionLocal, engine
from .ai.auth import InvalidCredentials, authenticate_user, create_access_token, current_session_id, current_user_id, hash_password, verify_access_token
from .ai.mhr_review_permissions import MhrReviewPermissionError, grant_reviewer_access, revoke_reviewer_access
from .ai.mhr_mapping_review_service import MhrMappingReviewSubmissionError, submit_mapping_review
from .ai.mhr_mapping_review_decisions import MhrMappingReviewDecisionError, decide_mapping_review
from .ai.mhr_review_credentials import MhrReviewCredentialError, MhrReviewCredentialKeyring, revoke_review_credential
from .ai.mhr_review_credential_admin_auth import MhrReviewCredentialAdminAuthError, authenticate_review_credential_admin_authorization, parse_review_credential_admin_keyring_json
from .ai.mhr_execution_authorization import MhrExecutionAuthorizationError, bind_mhr_rig_review_credential, require_mhr_execution_credential
from .ai.mhr_runtime_principals import MhrRuntimePrincipalError, resolve_active_runtime_credential, consume_runtime_nonce, purge_expired_runtime_nonces, register_runtime_principal, register_runtime_key, revoke_runtime_principal, revoke_runtime_key
from .ai.mhr_runtime_request_auth import MhrRuntimeAuthConfigError, MhrRuntimeRequestAuthError, parse_keyring_json, verify_request_signature
from .ai.mhr_runtime_admin_auth import MhrRuntimeAdminAuthError, authenticate_runtime_admin_authorization, parse_runtime_admin_keyring_json
from .ai.mhr_trusted_assets import MhrTrustedAssetError, MhrTrustedAssetStore, register_trusted_asset, read_active_trusted_asset
from .ai.muscle_experimental_dataset import MuscleExperimentalDatasetError, register_experimental_dataset, list_owned_experimental_datasets
from .ai.muscle_experimental_data_files import (
    MuscleExperimentalDataFileError, MuscleExperimentalDataFileStore,
    register_experimental_data_file, read_active_experimental_data_file,
    list_experimental_data_files,
)
from .ai.muscle_experiment_protocols import (
    MuscleExperimentProtocolError, create_experiment_protocol,
    list_owned_experiment_protocols,
)
from .ai.muscle_parameter_validation import (
    MuscleParameterValidationError, create_muscle_parameter_validation,
    list_owned_muscle_parameter_validations,
)
from .ai.muscle_parameter_validation_review import (
    MuscleParameterValidationReviewError, decide_muscle_parameter_validation,
    revoke_muscle_parameter_validation,
)
from .ai.muscle_parameter_analysis_runs import (
    MuscleParameterAnalysisRunError, prepare_muscle_parameter_analysis_run,
    queue_muscle_parameter_analysis_run,
)
from .ai.muscle_analysis_worker_auth import (
    AnalysisWorkerAuthError, authenticate_analysis_worker_request,
    parse_analysis_worker_keyring, register_analysis_worker_credential,
    revoke_analysis_worker_credential,
)
from .ai.muscle_analysis_worker_inputs import (
    AnalysisWorkerInputError, read_worker_run_manifest, read_worker_run_input_file,
)
from .ai.muscle_analysis_worker_admin_auth import (
    AnalysisWorkerAdminAuthError, authenticate_analysis_worker_admin_authorization,
    parse_analysis_worker_admin_keyring_json,
)
from .ai.muscle_analysis_worker_leases import (
    AnalysisWorkerLeaseError, claim_analysis_worker_task,
    heartbeat_analysis_worker_lease, validate_analysis_worker_lease,
    fail_expired_analysis_worker_leases, complete_analysis_worker_task,
    fail_analysis_worker_task,
)
from .ai.muscle_parameter_analysis_run_artifacts import (
    AnalysisRunArtifactError, list_owned_analysis_run_artifacts,
    read_owned_analysis_run_artifact, register_analysis_run_artifact,
)
from .ai.body_kinematics import BodyKinematicsError, apply_mhr_skeleton_pose, register_mhr_body_rig
from .ai.body_action_planner import BodyActionPlanError, build_body_action_plan, verify_body_action_approval
from .ai.body_action_safety import BodyActionSafetyError, evaluate_body_action_safety
from .ai.body_state_freshness import build_body_state_freshness_report
from .ai.body_balance import BodyBalanceError, evaluate_body_balance
from .ai.joint_dynamics import JointDynamicsError, step_body_control
from .ai.muscle_dynamics import MuscleDynamicsError, configure_muscle_profile, step_muscle_activation
from .ai.muscle_parameter_review import muscle_parameter_evidence_snapshot
from .ai.muscle_parameter_calibration import (
    MuscleCalibrationReviewError,
    create_muscle_calibration_review, revoke_muscle_calibration_review,
)
from .ai.camera_geometry import (CameraGeometryError, validate_camera_calibration, project_world_point_to_camera_pixel, evaluate_reprojection_quality, triangulate_camera_observations, select_synchronized_pose_landmark_bundle, triangulate_synchronized_pose_skeleton)
from .ai.simulation_world import (
    SimulationWorldError,
    add_world_object,
    create_simulation,
    record_observation as record_simulation_observation,
    record_simulation_event,
    update_world_track,
    reconcile_world_object_track_visibility,
    world_track_evidence_snapshot,
    set_simulation_status,
    step_simulation,
)
from .ai.agents import AgentProposal
from .ai.cognition import CognitionService, read_cycle_audit
from .ai.cognition_safety import cognition_proposal_sha256
from .ai.router import build_router_from_environment
from .ai.contracts import ModelProviderError, PerceptionInput
from .ai.media import MediaValidationError, discard_temporary_media, read_validated_audio, read_validated_image, store_temporary_media, validated_audio_duration_ms
from .models import MhrRuntimePrincipalRecord, MhrReviewerGrantRecord, MhrMappingReviewRecord, MhrMappingReviewEventRecord, MhrReviewCredentialRecord, MuscleActivationFrameRecord, MuscleParameterReviewRecord, AgentCycleRecord, AgentProposalRecord, AgentProposalReviewRecord, BodyActionPlanRecord, BodyActionExperienceCandidateRecord, BodyBalanceFrameRecord, BodyPoseRecord, BodyRigRecord, DriveEventRecord, DriveStateRecord, ExecutionEvent, GoalRecord, LifeRecord, MemoryRecord, MuscleProfileRecord, MhrActionRegistryRecord, PlanExecutionRecord, PlanRecord, PlanReviewRecord, PlanStepRecord, SimulationSessionRecord, SimulationTickRecord, WorldObjectRecord, WorldObservationRecord, WorldObjectTrackRecord, CameraCalibrationRecord, CameraSourceHeartbeatRecord, UserRecord, UserSessionRecord, MhrTrustedAssetRecord, MuscleExperimentalDatasetRecord, MuscleExperimentalDataAccessEventRecord, utc_now


# SQLite is the lightweight local/test backend. PostgreSQL schema changes are
# applied explicitly by Alembic before the API process starts.
if engine.dialect.name == "sqlite":
    Base.metadata.create_all(bind=engine)

app = FastAPI(title="My Digital Life API", version="0.2.0")


_DEFAULT_API_AUTH_TOKEN_PLACEHOLDER = "replace-with-a-random-secret-at-least-32-characters-long"


def _configured_api_auth_token() -> str | None:
    token = os.getenv("API_AUTH_TOKEN", "")
    if len(token) < 32 or secrets.compare_digest(token, _DEFAULT_API_AUTH_TOKEN_PLACEHOLDER):
        return None
    return token


@app.middleware("http")
async def require_api_bearer_token(request: Request, call_next):
    # Health checks stay public; every life/data API route fails closed when
    # the deployment has not been configured with a server-side secret.
    if request.url.path == "/health" or not request.url.path.startswith("/api/v1/"):
        return await call_next(request)
    worker_parts = request.url.path.split("/")
    is_analysis_worker_route = (
        request.method == "POST"
        and worker_parts[1:4] == ["api", "v1", "muscle-analysis-worker"]
        and (
            worker_parts[4:] == ["tasks", "claim"]
            or (
                len(worker_parts) == 7
                and worker_parts[4] == "runs"
                and worker_parts[6] in {"artifacts", "heartbeat", "manifest", "complete", "fail"}
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", worker_parts[5]) is not None
            )
            or (
                len(worker_parts) == 8
                and worker_parts[4] == "runs"
                and worker_parts[6] == "inputs"
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", worker_parts[5]) is not None
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", worker_parts[7]) is not None
            )
        )
    )
    if is_analysis_worker_route:
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 1 or request_length > 17 * 1024 * 1024:
            return JSONResponse(status_code=413, content={"detail": "分析 Worker 请求必须提供有效长度且不得超过 17 MiB"})
        if request.url.query:
            return JSONResponse(status_code=400, content={"detail": "分析 Worker 签名请求不得包含 query 参数"})
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return JSONResponse(status_code=415, content={"detail": "分析 Worker 请求仅接受 application/json"})
        # Worker 路由只豁免通用请求体限制；仍必须通过下面的全局 API Bearer 校验。
    runtime_parts = request.url.path.split("/")
    is_runtime_frame_route = (
        request.method == "POST"
        and len(runtime_parts) == 6
        and runtime_parts[1:4] == ["api", "v1", "mhr-runtime"]
        and runtime_parts[5] == "frames"
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", runtime_parts[4]) is not None
    )
    if is_runtime_frame_route:
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 320 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Runtime frame request size is missing or exceeds the 320 KiB limit"})
        if request.url.query:
            return JSONResponse(status_code=400, content={"detail": "Runtime frame requests must not contain query parameters"})
        return await call_next(request)
    if request.url.path.endswith("/media") or request.url.path.endswith("/media/audio"):
        # Multipart parsing happens before the endpoint receives UploadFile.
        # Require a bounded Content-Length to prevent unbounded parser spooling.
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 8 * 1024 * 1024 + 128 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Media request size is missing or exceeds the upload limit"})
    if request.method == "POST" and "/muscle-parameter-validations/" in request.url.path and request.url.path.endswith(("/decision", "/revoke")):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 8 * 1024:
            return JSONResponse(status_code=413, content={"detail": "参数验证审核请求缺少有效长度或超过 8 KiB 限制"})
    if request.method == "POST" and request.url.path.endswith("/muscle-parameter-validations"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 768 * 1024:
            return JSONResponse(status_code=413, content={"detail": "参数验证请求缺少有效长度或超过 768 KiB 限制"})
    if request.method == "POST" and "/muscle-experimental-datasets/" in request.url.path and request.url.path.endswith("/protocols"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 256 * 1024:
            return JSONResponse(status_code=413, content={"detail": "实验协议请求缺少有效长度或超过 256 KiB 限制"})
    if request.method == "POST" and "/muscle-experimental-datasets/" in request.url.path and request.url.path.endswith("/files"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if raw_length is None or request_length < 0 or request_length > 100 * 1024 * 1024 + 256 * 1024:
            return JSONResponse(status_code=413, content={"detail": "实验数据文件上传请求缺少有效长度或超过 100 MiB 限制"})
    if request.method == "POST" and request.url.path.endswith("/muscle-experimental-datasets"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 1_200_000:
            return JSONResponse(status_code=413, content={"detail": "肌肉实验数据集登记请求缺少有效长度或超过 1.2 MiB 限制"})
    if request.method == "POST" and request.url.path.endswith("/mhr/trusted-assets"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 100 * 1024 * 1024 + 256 * 1024:
            return JSONResponse(status_code=413, content={"detail": "MHR 资产上传请求缺少有效长度或超过 100 MiB 限制"})
    if request.method == "POST" and request.url.path.endswith("/mapping-credential"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 8 * 1024:
            return JSONResponse(status_code=413, content={"detail": "MHR Rig 凭证绑定请求缺少有效长度或超过 8 KiB"})
    if request.method == "POST" and "/mhr/mapping-review-credentials/" in request.url.path and request.url.path.endswith("/revoke"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 8 * 1024:
            return JSONResponse(status_code=413, content={"detail": "MHR 凭证撤销请求缺少有效长度或超过 8 KiB"})
    if request.url.path.startswith("/api/v1/muscle-analysis-worker-admin/"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else (
                0 if request.url.path.endswith("/revoke") else -1
            )
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 8 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Worker 管理请求缺少有效长度或超过 8 KiB 限制"})
    if request.url.path.startswith("/api/v1/mhr-runtime-admin/"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 8 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Runtime 管理请求缺少有效长度或超过 8 KiB"})
    if request.url.path.endswith("/mhr/mapping-reviews"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 1_200_000:
            return JSONResponse(
                status_code=413,
                content={"detail": "MHR mapping review request size is missing or exceeds the 1.2 MB limit"},
            )
    if "/mhr/mapping-reviews/" in request.url.path and request.url.path.endswith("/decision"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 8 * 1024:
            return JSONResponse(
                status_code=413,
                content={"detail": "MHR review decision request size is missing or exceeds the 8 KiB limit"},
            )
    if request.url.path.endswith("/mhr-rig") or request.url.path.endswith("/frames"):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 320 * 1024:
            return JSONResponse(status_code=413, content={"detail": "MHR skeleton request size is missing or exceeds the 320 KiB limit"})
    if (
        request.url.path.endswith("/simulations")
        or request.url.path.endswith("/objects")
        or (
            "/simulations/" in request.url.path
            and request.url.path.endswith(("/observations", "/events"))
        )
    ):
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 32 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Simulation setup request size is missing or exceeds the 32 KiB limit"})
    if "/calibration-reviews" in request.url.path and request.method in {"POST", "PUT", "PATCH"}:
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 8 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Muscle calibration review request size is missing or exceeds 8 KiB"})
    if request.url.path.endswith("/action-plans") or "/body-action-plans/" in request.url.path or "/body-action-experience-candidates/" in request.url.path:
        raw_length = request.headers.get("content-length")
        try:
            request_length = int(raw_length) if raw_length is not None else (
                0 if request.url.path.endswith(("/pause", "/cancel")) else -1
            )
        except ValueError:
            request_length = -1
        if request_length < 0 or request_length > 16 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Body action plan request size is missing or exceeds the 16 KiB limit"})
    if request.url.path in {"/api/v1/auth/register", "/api/v1/auth/login"}:
        return await call_next(request)

    configured_token = _configured_api_auth_token()
    if configured_token is None:
        return JSONResponse(
            status_code=503,
            content={"detail": "API authentication is not configured"},
        )

    authorization = request.headers.get("authorization", "")
    scheme, separator, supplied_token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer":
        return JSONResponse(status_code=401, content={"detail": "A valid bearer token is required"}, headers={"WWW-Authenticate": "Bearer"})
    is_admin = secrets.compare_digest(supplied_token, configured_token)
    user_id = None if is_admin else verify_access_token(supplied_token)
    if not is_admin and user_id is None:
        return JSONResponse(status_code=401, content={"detail": "A valid bearer token is required"}, headers={"WWW-Authenticate": "Bearer"})
    session_id = None
    if user_id is not None:
        session_id = user_id["jti"]
        user_id = user_id["sub"]
        with SessionLocal() as db:
            user = db.get(UserRecord, user_id)
            session = db.get(UserSessionRecord, session_id)
            if user is None or not user.is_active or session is None or session.user_id != user_id or session.revoked or session.expires_at <= int(datetime.now(timezone.utc).timestamp()):
                return JSONResponse(status_code=401, content={"detail": "Account session is invalid or expired"})
    user_context = current_user_id.set(user_id)
    session_context = current_session_id.set(session_id)
    try:
        return await call_next(request)
    finally:
        current_session_id.reset(session_context)
        current_user_id.reset(user_context)



class RegisterRequest(BaseModel):
    bootstrap_token: str = Field(min_length=32, max_length=512)
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=256)


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=12, max_length=256)


class AuthUserState(BaseModel):
    user_id: str
    username: str
    is_active: bool


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: int
    user: AuthUserState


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



class CognitionCycleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: str = Field(min_length=1, max_length=2000)
    observations: dict = Field(default_factory=dict)
    outcome: dict = Field(default_factory=dict)


class CognitionProposalReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=2000)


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


class ObservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    modality: Literal["vision", "audio", "spatial", "proprioception", "touch", "other"]
    content: str = Field(min_length=1, max_length=4000)
    source: str = Field(min_length=1, max_length=116)
    observed_at: datetime | None = None
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    uncertainty: str = Field(default="", max_length=1000)
    details: dict = Field(default_factory=dict)

    @field_validator("observed_at")
    @classmethod
    def observation_time_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Observation timestamps must include a timezone")
        return value

    @field_validator("details")
    @classmethod
    def validate_observation_details(cls, value: dict) -> dict:
        try:
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Observation details must contain finite JSON values") from exc
        if len(encoded) > 4000:
            raise ValueError("Observation details exceed 4000 characters")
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



class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    category: Literal["user_directed", "survival", "exploration", "social", "learning", "maintenance"] = "user_directed"
    priority: float = Field(default=0.5, ge=0.0, le=1.0)
    due_at: datetime | None = None
    context: dict = Field(default_factory=dict)

    @field_validator("due_at")
    @classmethod
    def goal_due_date_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Goal due_at must include a timezone")
        return value


class GoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: float | None = Field(default=None, ge=0.0, le=1.0)
    progress: float | None = Field(default=None, ge=0.0, le=1.0)
    status: Literal["proposed", "active", "paused", "completed", "abandoned"] | None = None


class GoalState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    goal_id: str
    entity_id: str
    title: str
    description: str
    category: str
    priority: float
    status: str
    progress: float
    source: str
    due_at: datetime | None
    context: dict
    created_at: datetime
    updated_at: datetime


class GoalRecommendation(BaseModel):
    goal: GoalState
    score: float
    drive_alignment: float
    base_priority: float
    drive_revision: int
    factors: dict[str, float]
    rationale: str


class PlanStepCreate(BaseModel):
    action: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=2000)
    parameters: dict = Field(default_factory=dict)


class PlanCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    rationale: str = Field(default="", max_length=4000)
    goal_id: str | None = None
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    steps: list[PlanStepCreate] = Field(min_length=1, max_length=32)


class PlanReviewCreate(CognitionProposalReviewCreate):
    pass


class MuscleExperimentalDatasetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_title: str = Field(min_length=1, max_length=512)
    source_authors: list[str] = Field(min_length=1, max_length=100)
    source_doi: str | None = Field(default=None, max_length=256)
    source_url: str = Field(min_length=1, max_length=2048)
    source_version: str = Field(min_length=1, max_length=128)
    published_at: datetime | None = None
    license_identifier: str = Field(min_length=1, max_length=128)
    license_url: str | None = Field(default=None, max_length=2048)
    ethics_statement: str | None = Field(default=None, max_length=10000)
    consent_statement: str | None = Field(default=None, max_length=10000)
    dataset_scope: str = Field(min_length=1, max_length=10000)
    target_muscles: list[str] = Field(min_length=1, max_length=256)
    measurement_modalities: list[str] = Field(min_length=1, max_length=64)
    source_manifest: dict

    @field_validator("published_at")
    @classmethod
    def published_at_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("published_at 必须包含时区")
        return value


class MuscleExperimentProtocolCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pseudonymous_subject_code: str = Field(min_length=1, max_length=128)
    target_muscle: str = Field(min_length=1, max_length=128)
    task_type: str = Field(min_length=1, max_length=128)
    measurement_kind: Literal["direct_measurement", "researcher_estimate", "model_derived"]
    device_name: str = Field(min_length=1, max_length=255)
    device_configuration: dict = Field(default_factory=dict)
    calibration_file_id: str | None = Field(default=None, max_length=36)
    sampling_rate_hz: float | None = Field(default=None, gt=0, le=1_000_000, allow_inf_nan=False)
    posture_description: str | None = Field(default=None, max_length=4000)
    joint_angles: dict
    external_load_value: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    external_load_unit: str | None = Field(default=None, max_length=64)
    mvc_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    time_sync_method: str | None = Field(default=None, max_length=255)
    units: dict
    processing_steps: list[dict] = Field(default_factory=list, max_length=64)
    missing_data: dict = Field(default_factory=dict)
    exclusion_criteria: str | None = Field(default=None, max_length=4000)
    measurement_uncertainty: dict = Field(default_factory=dict)


class MuscleParameterValidationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(min_length=1, max_length=36)
    protocol_id: str = Field(min_length=1, max_length=36)
    muscle_id: str = Field(min_length=1, max_length=36)
    analysis_code_commit: str = Field(min_length=40, max_length=64, pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")
    dependency_lock_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")
    split_rule: dict
    target_metrics: dict
    statistics: dict
    uncertainty: dict
    acceptance_thresholds: dict
    scope: dict
    evidence_files: list[dict] = Field(min_length=1, max_length=128)


class MuscleParameterValidationDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["passed_for_scope", "insufficient_data", "failed"]
    reason: str = Field(min_length=8, max_length=2000)
    reviewer_attestation: str = Field(min_length=100, max_length=4000)


class MuscleParameterValidationRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=8, max_length=2000)


class MhrMappingReviewSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_family: str = Field(min_length=1, max_length=256)
    mapping_document_json: str = Field(min_length=1, max_length=1_048_576)
    mapping_document_sha256: str = Field(min_length=64, max_length=64)
    source_model_sha256: str = Field(min_length=64, max_length=64)
    source_reference_pose_sha256: str = Field(min_length=64, max_length=64)
    target_rig_sha256: str = Field(min_length=64, max_length=64)
    metadata_revision: str = Field(min_length=1, max_length=128)
    source_model_asset_id: str = Field(min_length=1, max_length=36)
    reference_pose_asset_id: str = Field(min_length=1, max_length=36)
    target_rig_asset_id: str = Field(min_length=1, max_length=36)
    metadata_asset_id: str = Field(min_length=1, max_length=36)


class MhrMappingReviewState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    review_id: str
    entity_id: str
    model_family: str
    document_revision: int
    decision: str
    mapping_document_sha256: str
    source_model_sha256: str
    source_reference_pose_sha256: str
    target_rig_sha256: str
    metadata_revision: str
    source_model_asset_id: str | None = None
    reference_pose_asset_id: str | None = None
    target_rig_asset_id: str | None = None
    metadata_asset_id: str | None = None
    submitted_by: str
    created_at: datetime


class MhrMappingReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=2000)


class MhrReviewCredentialRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=1800)


class MhrReviewCredentialState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    credential_id: str
    review_id: str
    entity_id: str
    key_id: str
    status: str
    issued_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    revocation_reason: str | None


class MhrReviewerGrantCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_user_id: str = Field(min_length=1, max_length=36)
    model_family: str = Field(min_length=1, max_length=256)
    grant_reason: str = Field(min_length=1, max_length=2000)
    expires_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def expiry_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("expires_at 必须包含时区")
        return value


class MhrReviewerGrantRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revoke_reason: str = Field(min_length=1, max_length=2000)


class MhrReviewerGrantState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    grant_id: str
    user_id: str
    model_family: str
    status: str
    granted_by: str
    grant_reason: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    revoked_by: str | None
    revocation_reason: str | None


class MhrActionRegistryWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document: str = Field(min_length=2, max_length=8 * 1024 * 1024)
    expected_revision: int = Field(ge=0)


def _validate_mhr_skeleton_payload(value: dict) -> dict:
    if not isinstance(value, dict):
        raise ValueError("MHR skeleton must be a JSON object")
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("MHR skeleton must contain finite JSON values") from exc
    if len(encoded.encode("utf-8")) > 256 * 1024:
        raise ValueError("MHR skeleton payload exceeds 256 KiB")
    return value


class SimulationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_name: str = Field(min_length=1, max_length=120)
    seed: int = Field(default=0, ge=-(2**31), lt=2**31, strict=True)
    world_state: dict = Field(default_factory=dict)


class SimulationTickRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delta_seconds: float = Field(gt=0, le=1, allow_inf_nan=False)


class SimulationStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["running", "paused", "completed", "aborted"]


class WorldObjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["agent", "prop", "hazard", "location", "resource"]
    name: str = Field(min_length=1, max_length=120)
    properties: dict = Field(default_factory=dict)
    position: dict = Field(default_factory=dict)


def _validate_simulation_payload(value: dict) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Simulation payload must be a JSON object")
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Simulation payload must contain finite JSON values") from exc
    if len(encoded) > 4000:
        raise ValueError("Simulation payload exceeds 4000 characters")
    return value


class SimulationObservationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_type: Literal["visual", "proximity", "collision", "state_change", "interaction", "system"]
    payload: dict = Field(default_factory=dict)
    subject_object_id: str | None = Field(default=None, min_length=1, max_length=36)
    external_observation_id: str | None = Field(default=None, min_length=1, max_length=128)
    observed_at: datetime | None = None

    @field_validator("payload")
    @classmethod
    def validate_payload(cls, value: dict) -> dict:
        return _validate_simulation_payload(value)

    @field_validator("observed_at")
    @classmethod
    def require_timezone_aware_observation_time(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Simulation observation timestamps must include a timezone")
        return value


class WorldTrackUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    object_id: str = Field(min_length=1, max_length=36)
    source_id: str = Field(min_length=1, max_length=128)
    track_id: str = Field(min_length=1, max_length=128)
    frame_sequence: int = Field(ge=1, strict=True)
    detection_state: Literal["visible", "occluded", "missing"]
    confidence: float = Field(ge=0.0, le=1.0)
    observed_at: datetime | None = None
    clock_sync_id: str | None = Field(default=None, min_length=1, max_length=36)

    @field_validator("confidence", mode="before")
    @classmethod
    def reject_boolean_track_confidence(cls, value):
        if isinstance(value, bool):
            raise ValueError("Track confidence must be numeric, not boolean")
        return value

    @field_validator("observed_at")
    @classmethod
    def require_timezone_aware_track_time(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Track timestamps must include a timezone")
        return value


class CameraClockSyncBeginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=128)

    @field_validator("source_id")
    @classmethod
    def validate_clock_sync_source_id(cls, value):
        if not value.strip():
            raise ValueError("Camera source_id cannot be blank")
        return value


class CameraClockSyncCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=128)
    sync_id: str = Field(min_length=1, max_length=36)
    client_sent_at: datetime
    client_received_at: datetime

    @field_validator("source_id")
    @classmethod
    def validate_clock_complete_source_id(cls, value):
        if not value.strip():
            raise ValueError("Camera source_id cannot be blank")
        return value

    @field_validator("client_sent_at", "client_received_at")
    @classmethod
    def require_timezone_aware_clock_times(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Clock synchronization timestamps must include a timezone")
        return value


class CameraHeartbeatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=128)

    @field_validator("source_id")
    @classmethod
    def validate_heartbeat_source_id(cls, value):
        if not value.strip():
            raise ValueError("Camera source_id cannot be blank")
        return value


class CameraCalibrationQualityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=1, strict=True)
    samples: list[dict] = Field(min_length=4, max_length=500)
    max_rmse_px: float = Field(default=2.0, gt=0, le=50)
    max_p95_px: float = Field(default=4.0, gt=0, le=100)

    @field_validator("source_id")
    @classmethod
    def validate_quality_source_id(cls, value):
        if not value.strip():
            raise ValueError("Camera source_id cannot be blank")
        return value

    @field_validator("samples")
    @classmethod
    def validate_quality_samples(cls, value):
        for index, sample in enumerate(value):
            if not isinstance(sample, dict) or set(sample) != {"world_point", "observed_pixel"}:
                raise ValueError(f"Sample {index} must contain world_point and observed_pixel")
            point, pixel = sample["world_point"], sample["observed_pixel"]
            if not isinstance(point, dict) or set(point) != {"x", "y", "z"}:
                raise ValueError(f"Sample {index} world_point must contain x, y and z")
            if not isinstance(pixel, dict) or set(pixel) != {"u", "v"}:
                raise ValueError(f"Sample {index} observed_pixel must contain u and v")
            for number in [*point.values(), *pixel.values()]:
                if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(float(number)):
                    raise ValueError(f"Sample {index} contains a non-finite or non-numeric coordinate")
        return value


class WorldPointProjectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    world_point: dict


class CameraTriangulationObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=128)
    calibration_revision: int = Field(ge=1, strict=True)
    clock_sync_id: str = Field(min_length=1, max_length=36)
    observed_at: datetime
    observed_pixel: dict

    @field_validator("source_id", "clock_sync_id")
    @classmethod
    def validate_triangulation_identifiers(cls, value):
        if not value.strip():
            raise ValueError("Triangulation identifiers cannot be blank")
        return value

    @field_validator("observed_at")
    @classmethod
    def require_timezone_aware_triangulation_time(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Triangulation timestamps must include a timezone")
        return value

    @field_validator("observed_pixel")
    @classmethod
    def validate_triangulation_pixel(cls, value):
        if not isinstance(value, dict) or set(value) != {"u", "v"}:
            raise ValueError("observed_pixel must contain exactly u and v")
        for key, number in value.items():
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(float(number)):
                raise ValueError(f"observed_pixel.{key} must be finite numeric data")
        return value


class CameraTriangulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    landmark_id: str = Field(min_length=1, max_length=128)
    observations: list[CameraTriangulationObservation] = Field(min_length=2, max_length=8)
    max_time_skew_ms: float = Field(default=20.0, gt=0, le=100)
    max_reprojection_error_px: float = Field(default=3.0, gt=0, le=20)
    min_parallax_angle_deg: float = Field(default=1.0, ge=0.1, le=30)

    @field_validator("landmark_id")
    @classmethod
    def validate_landmark_id(cls, value):
        if not value.strip():
            raise ValueError("landmark_id cannot be blank")
        return value

    @field_validator("observations")
    @classmethod
    def validate_unique_triangulation_sources(cls, value):
        source_ids = [item.source_id.strip() for item in value]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("Triangulation observations must use distinct camera sources")
        return value

    @field_validator("max_time_skew_ms", "max_reprojection_error_px", "min_parallax_angle_deg", mode="before")
    @classmethod
    def reject_boolean_triangulation_thresholds(cls, value):
        if isinstance(value, bool):
            raise ValueError("Triangulation thresholds must be numeric, not boolean")
        return value


class CameraCalibrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=0, strict=True)
    image_width: int = Field(ge=1, le=16384, strict=True)
    image_height: int = Field(ge=1, le=16384, strict=True)
    intrinsics: dict
    camera_to_world: list
    distortion_model: Literal["none", "brown_conrady"] = "none"
    distortion_coefficients: list[float] = Field(default_factory=list)

    @field_validator("source_id")
    @classmethod
    def validate_camera_source_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Camera source_id cannot be blank")
        return value

    @field_validator("distortion_coefficients", mode="before")
    @classmethod
    def reject_boolean_distortion_coefficients(cls, value):
        if not isinstance(value, list) or any(isinstance(item, bool) for item in value):
            raise ValueError("Distortion coefficients must be a numeric list")
        return value


class SimulationEventCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_event_id: str = Field(min_length=1, max_length=128)
    event_type: Literal[
        "rest_completed",
        "social_interaction_positive",
        "social_interaction_negative",
        "hazard_detected",
        "hazard_resolved",
        "exploration_completed",
        "learning_completed",
        "task_failed",
        "goal_step_completed",
    ]
    observation_ids: list[str] = Field(min_length=1, max_length=10)
    payload: dict = Field(default_factory=dict)

    @field_validator("observation_ids")
    @classmethod
    def validate_observation_ids(cls, value: list[str]) -> list[str]:
        if (
            any(not item.strip() or len(item) > 128 for item in value)
            or len(value) != len(set(value))
        ):
            raise ValueError("Observation IDs must be unique non-empty strings")
        return value

    @field_validator("payload")
    @classmethod
    def validate_payload(cls, value: dict) -> dict:
        return _validate_simulation_payload(value)


class MhrRigRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skeleton: dict
    joint_limits: dict = Field(default_factory=dict)

    @field_validator("skeleton")
    @classmethod
    def validate_skeleton(cls, value: dict) -> dict:
        return _validate_mhr_skeleton_payload(value)


class MhrRigReviewCredentialBindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential_id: str = Field(min_length=36, max_length=36)


class MhrRigFrameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0, strict=True)
    skeleton: dict

    @field_validator("skeleton")
    @classmethod
    def validate_skeleton(cls, value: dict) -> dict:
        return _validate_mhr_skeleton_payload(value)


class BodyActionPlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_pose_revision: int = Field(ge=0, strict=True)
    excitations: dict
    delta_seconds: float = Field(gt=0.0, le=0.05)
    steps: int = Field(ge=1, le=20, strict=True)
    source: Literal["owner_or_agent_review", "owner_directed"] = "owner_or_agent_review"
    goal_id: str | None = Field(default=None, min_length=1, max_length=36)
    goal_progress_delta: float | None = Field(default=None, gt=0.0, le=1.0)

    @field_validator("goal_progress_delta", mode="before")
    @classmethod
    def reject_boolean_goal_progress_delta(cls, value):
        if isinstance(value, bool):
            raise ValueError("goal_progress_delta must be numeric, not boolean")
        return value

    @field_validator("excitations", mode="before")
    @classmethod
    def validate_excitations(cls, value):
        if not isinstance(value, dict) or not 1 <= len(value) <= 64:
            raise ValueError("excitations must contain 1 to 64 muscle names")
        if any(not isinstance(name, str) or isinstance(amount, bool) or not isinstance(amount, (int, float)) for name, amount in value.items()):
            raise ValueError("Excitations must map muscle names to numeric values")
        return value

    @field_validator("delta_seconds", mode="before")
    @classmethod
    def reject_boolean_timestep(cls, value):
        if isinstance(value, bool):
            raise ValueError("delta_seconds must be numeric, not boolean")
        return value


class BodyActionPlanReplanCreate(BodyActionPlanCreate):
    """基于失败检查点创建新计划；新计划仍必须独立审核。"""
    replan_reason: str = Field(min_length=8, max_length=2000)


class BodyActionPlanReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    approved_plan_sha256: str = Field(min_length=64, max_length=64)
    note: str = Field(default="", max_length=2000)

class BodyActionExperienceReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=2000)


class MuscleProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    origin_joint: str = Field(min_length=1, max_length=120)
    insertion_joint: str = Field(min_length=1, max_length=120)
    target_joint: str = Field(min_length=1, max_length=120)
    max_isometric_force_n: float = Field(gt=0.0, le=10000.0)
    optimal_fiber_length_m: float = Field(gt=0.0, le=1.0)
    tendon_slack_length_m: float = Field(ge=0.0, le=2.0)
    pennation_angle_rad: float = Field(ge=0.0, lt=1.499)
    moment_arm_m: float = Field(ge=0.001, le=0.2)
    torque_axis_xyz: list
    origin_offset_m: list | None = None
    insertion_offset_m: list | None = None
    activation_tau_s: float = Field(default=0.04, ge=0.01, le=2.0)
    moment_arm_mode: Literal["fixed", "geometric"] = "fixed"
    via_points: list[dict] = Field(default_factory=list, max_length=30)
    joint_contributions: list[dict] = Field(default_factory=list, max_length=16)
    parameter_source_type: Literal["assumed", "literature", "measured"] = "assumed"
    parameter_source_name: str | None = Field(default=None, max_length=240)
    parameter_source_version: str | None = Field(default=None, max_length=120)
    parameter_source_locator: str | None = Field(default=None, max_length=1000)
    parameter_source_license: str | None = Field(default=None, max_length=240)
    parameter_source_sha256: str | None = Field(default=None, min_length=64, max_length=64, pattern=r"^[a-fA-F0-9]{64}$")

    @field_validator(
        "max_isometric_force_n", "optimal_fiber_length_m", "tendon_slack_length_m",
        "pennation_angle_rad", "moment_arm_m", "activation_tau_s", mode="before",
    )
    @classmethod
    def reject_boolean_muscle_parameters(cls, value):
        if isinstance(value, bool):
            raise ValueError("Muscle parameters must be numeric, not boolean")
        return value


class MuscleActivationStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    excitations: dict[str, float] = Field(min_length=1, max_length=64)
    delta_seconds: float = Field(gt=0.0, le=0.25)

    @field_validator("excitations", mode="before")
    @classmethod
    def validate_muscle_excitations(cls, value):
        if not isinstance(value, dict) or not 1 <= len(value) <= 64:
            raise ValueError("excitations must contain 1 to 64 muscle names")
        for name, amount in value.items():
            if not isinstance(name, str) or not name or len(name) > 120:
                raise ValueError("Excitation keys must be non-empty muscle names")
            if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                raise ValueError("Excitations must be finite numeric values between 0 and 1")
            if not math.isfinite(float(amount)) or not 0.0 <= float(amount) <= 1.0:
                raise ValueError("Excitations must be finite numeric values between 0 and 1")
        return value

    @field_validator("delta_seconds", mode="before")
    @classmethod
    def reject_boolean_muscle_timestep(cls, value):
        if isinstance(value, bool):
            raise ValueError("delta_seconds must be numeric, not boolean")
        return value


class MuscleParameterReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["accept_for_external_validation", "reject"]
    evidence_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[a-fA-F0-9]{64}$")
    idempotency_key: str = Field(min_length=12, max_length=96, pattern=r"^[a-zA-Z0-9._:-]+$")
    note: str = Field(min_length=8, max_length=2000)


class MuscleParameterCalibrationReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    evidence_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[a-fA-F0-9]{64}$")
    idempotency_key: str = Field(min_length=12, max_length=96, pattern=r"^[a-zA-Z0-9._:-]+$")
    reviewer_attestation: str = Field(min_length=100, max_length=4000)
    note: str = Field(min_length=8, max_length=2000)


class MuscleParameterCalibrationRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=8, max_length=2000)


class BodyActionPlanExecute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved_plan_sha256: str = Field(min_length=64, max_length=64)
    expected_execution_step: int | None = Field(default=None, ge=0, strict=True)


class PlanStepResultCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["completed", "failed", "cancelled"]
    revision: int = Field(ge=1)
    detail: str = Field(default="", max_length=1000)


class PlanStepState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    step_id: str
    ordinal: int
    action: str
    description: str
    parameters: dict
    status: str
    requires_approval: bool
    revision: int
    result_detail: str | None


class PlanState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    plan_id: str
    entity_id: str
    goal_id: str | None
    source_proposal_id: str | None
    title: str
    rationale: str
    status: str
    confidence: float
    approval_required: bool
    created_at: datetime
    updated_at: datetime
    steps: list[PlanStepState]



class DriveUpdate(BaseModel):
    energy_need: float | None = Field(default=None, ge=0.0, le=1.0)
    social_need: float | None = Field(default=None, ge=0.0, le=1.0)
    safety_need: float | None = Field(default=None, ge=0.0, le=1.0)
    comfort_need: float | None = Field(default=None, ge=0.0, le=1.0)
    curiosity_drive: float | None = Field(default=None, ge=0.0, le=1.0)
    competence_drive: float | None = Field(default=None, ge=0.0, le=1.0)
    reason: str = Field(min_length=1, max_length=500)
    source: Literal["user", "simulation", "agent", "system"] = "user"


class DriveState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    entity_id: str
    energy_need: float
    social_need: float
    safety_need: float
    comfort_need: float
    curiosity_drive: float
    competence_drive: float
    revision: int
    updated_at: datetime


class DriveEventState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    entity_id: str
    revision: int
    reason: str
    source: str
    changes: dict
    snapshot: dict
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
    owner_id = current_user_id.get()
    if owner_id is not None:
        statement = statement.where(LifeRecord.owner_user_id == owner_id)
    state = db.scalar(statement)
    if state is None:
        raise HTTPException(status_code=404, detail="Digital life not found")
    return state

def _require_mhr_life_write_owner(life: LifeRecord) -> None:
    """MHR Rig 注册与姿态写入不得由全局管理员令牌代替生命所有者会话。"""
    caller_id = current_user_id.get()
    if life.owner_user_id is not None and caller_id != life.owner_user_id:
        raise HTTPException(status_code=403, detail="MHR 骨架注册和姿态写入必须由生命所有者账户执行")


def _snapshot(state: LifeRecord) -> LifeState:
    return LifeState.model_validate(state)


def _mhr_review_credential_keyring() -> MhrReviewCredentialKeyring:
    try:
        return MhrReviewCredentialKeyring.from_json(os.getenv("MHR_REVIEW_CREDENTIAL_HMAC_KEYRING_JSON", ""))
    except MhrReviewCredentialError as exc:
        raise HTTPException(status_code=503, detail=f"MHR 审核凭证签名配置不可用：{exc}") from exc


def _mhr_admin_bearer_token(request: Request) -> str:
    authorization = request.headers.get("authorization", "")
    scheme, separator, supplied_token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not supplied_token:
        raise HTTPException(status_code=401, detail="需要有效的管理员 Bearer 令牌")
    return supplied_token


@app.post(
    "/api/v1/life/{entity_id}/mhr/mapping-reviews",
    response_model=MhrMappingReviewState,
    status_code=201,
)
def create_mhr_mapping_review(
    entity_id: str,
    payload: MhrMappingReviewSubmitRequest,
):
    submitter_user_id = current_user_id.get()
    if not submitter_user_id:
        raise HTTPException(status_code=401, detail="映射审核提交必须使用已登录的用户会话")
    with SessionLocal() as db:
        try:
            review = submit_mapping_review(
                db,
                entity_id=entity_id,
                submitter_user_id=submitter_user_id,
                model_family=payload.model_family,
                mapping_document_json=payload.mapping_document_json,
                mapping_document_sha256=payload.mapping_document_sha256,
                source_model_sha256=payload.source_model_sha256,
                source_reference_pose_sha256=payload.source_reference_pose_sha256,
                target_rig_sha256=payload.target_rig_sha256,
                metadata_revision=payload.metadata_revision,
                source_model_asset_id=payload.source_model_asset_id,
                reference_pose_asset_id=payload.reference_pose_asset_id,
                target_rig_asset_id=payload.target_rig_asset_id,
                metadata_asset_id=payload.metadata_asset_id,
                asset_store=_mhr_trusted_asset_store(),
            )
            db.commit()
            db.refresh(review)
            return MhrMappingReviewState.model_validate(review)
        except MhrMappingReviewSubmissionError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="映射审核版本冲突，请重新提交") from exc


@app.post(
    "/api/v1/life/{entity_id}/mhr/mapping-reviews/{review_id}/decision",
    response_model=MhrMappingReviewState,
)
def decide_mhr_mapping_review(
    entity_id: str,
    review_id: str,
    payload: MhrMappingReviewDecisionRequest,
):
    reviewer_user_id = current_user_id.get()
    if not reviewer_user_id:
        raise HTTPException(status_code=401, detail="映射审核必须使用已登录的审核员会话")
    with SessionLocal() as db:
        try:
            review = decide_mapping_review(
                db,
                review_id=review_id,
                entity_id=entity_id,
                reviewer_user_id=reviewer_user_id,
                decision=payload.decision,
                note=payload.note,
                asset_store=_mhr_trusted_asset_store(),
                credential_keyring=_mhr_review_credential_keyring() if payload.decision == "approved" else None,
            )
            db.commit()
            db.refresh(review)
            return MhrMappingReviewState.model_validate(review)
        except MhrMappingReviewDecisionError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="审核决定发生并发冲突，请刷新后重试") from exc


def _mhr_review_credential_admin_operator(request: Request) -> str:
    raw_keyring = os.getenv("MHR_REVIEW_CREDENTIAL_ADMIN_KEYRING_JSON", "")
    try:
        keyring = parse_review_credential_admin_keyring_json(raw_keyring)
    except MhrReviewCredentialAdminAuthError as exc:
        raise HTTPException(status_code=503, detail="MHR 凭证管理员密钥环未配置或配置无效") from exc
    authorization = request.headers.get("x-mhr-review-credential-admin-authorization", "")
    try:
        return authenticate_review_credential_admin_authorization(authorization, keyring)
    except MhrReviewCredentialAdminAuthError as exc:
        raise HTTPException(status_code=401, detail="MHR 凭证管理员身份验证失败") from exc


@app.post(
    "/api/v1/life/{entity_id}/mhr/mapping-review-credentials/{credential_id}/revoke",
    response_model=MhrReviewCredentialState,
)
def revoke_mhr_mapping_review_credential(
    entity_id: str,
    credential_id: str,
    payload: MhrReviewCredentialRevokeRequest,
    request: Request,
):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="撤销 MHR 审核凭证必须使用生命所有者用户会话")
    operator_id = _mhr_review_credential_admin_operator(request)
    with SessionLocal() as db:
        try:
            life = _get_life(db, entity_id, lock=True)
            _require_mhr_life_write_owner(life)
            credential = db.scalar(select(MhrReviewCredentialRecord).where(
                MhrReviewCredentialRecord.credential_id == credential_id,
                MhrReviewCredentialRecord.entity_id == entity_id,
            ).with_for_update())
            if credential is None:
                raise HTTPException(status_code=404, detail="MHR 审核凭证不存在")
            review = db.scalar(select(MhrMappingReviewRecord).where(
                MhrMappingReviewRecord.review_id == credential.review_id,
                MhrMappingReviewRecord.entity_id == entity_id,
            ).with_for_update())
            if review is None:
                raise HTTPException(status_code=404, detail="MHR 映射审核记录不存在")
            revoked = revoke_review_credential(
                db, credential_id=credential_id, reason=payload.reason,
            )
            latest_sequence = db.scalar(select(MhrMappingReviewEventRecord.event_sequence).where(
                MhrMappingReviewEventRecord.review_id == review.review_id,
            ).order_by(MhrMappingReviewEventRecord.event_sequence.desc()).limit(1)) or 0
            db.add(MhrMappingReviewEventRecord(
                event_id=str(uuid4()), review_id=review.review_id,
                event_sequence=latest_sequence + 1, event_type="revoked",
                actor_user_id=owner_user_id,
                note=f"凭证撤销操作员：{operator_id}；原因：{payload.reason.strip()}",
            ))
            db.commit()
            db.refresh(revoked)
            return MhrReviewCredentialState.model_validate(revoked)
        except MhrReviewCredentialError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except HTTPException:
            db.rollback()
            raise
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="凭证撤销发生并发冲突，请刷新后重试") from exc


@app.post(
    "/api/v1/admin/mhr/reviewer-grants",
    response_model=MhrReviewerGrantState,
    status_code=201,
)
def create_mhr_reviewer_grant(
    payload: MhrReviewerGrantCreateRequest,
    request: Request,
):
    with SessionLocal() as db:
        try:
            grant = grant_reviewer_access(
                db,
                _mhr_admin_bearer_token(request),
                payload.reviewer_user_id,
                payload.model_family,
                payload.grant_reason,
                payload.expires_at,
            )
            db.commit()
            db.refresh(grant)
            return MhrReviewerGrantState.model_validate(grant)
        except MhrReviewPermissionError as exc:
            db.rollback()
            raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post(
    "/api/v1/admin/mhr/reviewer-grants/{grant_id}/revoke",
    response_model=MhrReviewerGrantState,
)
def revoke_mhr_reviewer_grant(
    grant_id: str,
    payload: MhrReviewerGrantRevokeRequest,
    request: Request,
):
    with SessionLocal() as db:
        try:
            grant = revoke_reviewer_access(
                db,
                _mhr_admin_bearer_token(request),
                grant_id,
                payload.revoke_reason,
            )
            db.commit()
            db.refresh(grant)
            return MhrReviewerGrantState.model_validate(grant)
        except MhrReviewPermissionError as exc:
            db.rollback()
            raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/v1/auth/register", response_model=AuthUserState)
def register_account(payload: RegisterRequest):
    bootstrap = _configured_api_auth_token()
    if bootstrap is None:
        raise HTTPException(status_code=503, detail="API authentication is not configured")
    if not secrets.compare_digest(payload.bootstrap_token, bootstrap):
        raise HTTPException(status_code=403, detail="Invalid account registration bootstrap credential")
    with SessionLocal() as db:
        if db.scalar(select(UserRecord).where(UserRecord.username == payload.username)):
            raise HTTPException(status_code=409, detail="Username is already registered")
        user = UserRecord(user_id=str(uuid4()), username=payload.username, password_hash=hash_password(payload.password), is_active=True)
        db.add(user)
        db.commit()
        db.refresh(user)
        return AuthUserState(user_id=user.user_id, username=user.username, is_active=user.is_active)


@app.post("/api/v1/auth/login", response_model=AuthTokenResponse)
def login_account(payload: LoginRequest):
    if _configured_api_auth_token() is None:
        raise HTTPException(status_code=503, detail="API authentication is not configured")
    with SessionLocal() as db:
        try:
            user = authenticate_user(db, payload.username, payload.password)
        except InvalidCredentials:
            raise HTTPException(status_code=401, detail="Invalid username or password")
        token, expires, session_id = create_access_token(user.user_id)
        db.add(UserSessionRecord(session_id=session_id, user_id=user.user_id, expires_at=expires, revoked=False))
        db.commit()
        return AuthTokenResponse(access_token=token, expires_at=expires, user=AuthUserState(user_id=user.user_id, username=user.username, is_active=user.is_active))


@app.post("/api/v1/auth/logout")
def logout_account():
    session_id = current_session_id.get()
    if session_id is None:
        raise HTTPException(status_code=400, detail="User account session required")
    with SessionLocal() as db:
        session = db.get(UserSessionRecord, session_id)
        if session is None:
            raise HTTPException(status_code=401, detail="Account session is invalid")
        session.revoked = True
        db.commit()
    return {"status": "logged_out"}


@app.get("/api/v1/auth/me", response_model=AuthUserState)
def current_account():
    user_id = current_user_id.get()
    if user_id is None:
        raise HTTPException(status_code=400, detail="User account token required")
    with SessionLocal() as db:
        user = db.get(UserRecord, user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail="User account is inactive")
        return AuthUserState(user_id=user.user_id, username=user.username, is_active=user.is_active)


@app.get("/health")
def health():
    return {"status": "ok", "service": "my-digital-life-api", "version": "0.2.0"}


@app.post("/api/v1/life", response_model=LifeState)
def create_life():
    with SessionLocal() as db:
        state = LifeRecord(entity_id=str(uuid4()), owner_user_id=current_user_id.get())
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
    if command.parameters:
        raise HTTPException(status_code=422, detail="The current MHR action contract accepts empty parameters only")

    with SessionLocal() as db:
        state = _get_life(db, entity_id, lock=True)
        caller_id = current_user_id.get()
        if state.owner_user_id is not None and caller_id != state.owner_user_id:
            raise HTTPException(status_code=403, detail="Only the owning account may control this life")

        if state.status == "STOPPED" and action != "STOP":
            raise HTTPException(status_code=409, detail="Life is stopped; reset is required")

        if action == "PAUSE":
            if state.status == "PAUSED":
                raise HTTPException(status_code=409, detail="Life is already paused")
            state.status = "PAUSED"
            plan_execution = db.scalar(select(PlanExecutionRecord).where(
                PlanExecutionRecord.execution_id == state.execution_id,
                PlanExecutionRecord.status == "running",
            )) if state.execution_id else None
            if plan_execution is not None:
                state.execution_status = "paused"
                state.execution_revision += 1
                db.add(ExecutionEvent(
                    entity_id=entity_id, execution_id=plan_execution.execution_id,
                    revision=state.execution_revision, status="paused", detail="Owner paused plan execution",
                ))
        elif action == "RESUME":
            if state.status != "PAUSED":
                raise HTTPException(status_code=409, detail="Life is not paused")
            state.status = "ACTING" if state.last_action != "IDLE" else "IDLE"
            plan_execution = db.scalar(select(PlanExecutionRecord).where(
                PlanExecutionRecord.execution_id == state.execution_id,
                PlanExecutionRecord.status == "running",
            )) if state.execution_id else None
            if plan_execution is not None:
                state.execution_status = "running"
                state.execution_revision += 1
                db.add(ExecutionEvent(
                    entity_id=entity_id, execution_id=plan_execution.execution_id,
                    revision=state.execution_revision, status="running", detail="Owner resumed plan execution",
                ))
        elif action == "STOP":
            state.status = "STOPPED"
            state.autonomy_enabled = False
            plan_execution = db.scalar(select(PlanExecutionRecord).where(
                PlanExecutionRecord.execution_id == state.execution_id,
                PlanExecutionRecord.status == "running",
            )) if state.execution_id else None
            if plan_execution is not None:
                plan = db.scalar(select(PlanRecord).options(selectinload(PlanRecord.steps)).where(
                    PlanRecord.plan_id == plan_execution.plan_id,
                ).with_for_update())
                if plan is not None:
                    for step in plan.steps:
                        if step.step_id == plan_execution.current_step_id and step.status == "running":
                            step.status = "cancelled"
                            step.result_detail = "Owner emergency stop cancelled the active step."
                            step.revision += 1
                        elif step.status == "pending":
                            step.status = "skipped"
                    plan.status = "cancelled"
                plan_execution.status = "cancelled"
                plan_execution.current_step_id = None
                plan_execution.finished_at = utc_now()
                state.execution_status = "cancelled"
                state.execution_revision += 1
                db.add(ExecutionEvent(
                    entity_id=entity_id, execution_id=plan_execution.execution_id,
                    revision=state.execution_revision, status="cancelled", detail="Owner emergency stop cancelled plan execution",
                ))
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
        caller_id = current_user_id.get()
        if state.owner_user_id is not None and caller_id != state.owner_user_id:
            raise HTTPException(status_code=403, detail="Only the owning account may report execution results")
        if state.execution_id != request_id:
            raise HTTPException(status_code=409, detail="Execution request is stale or unknown")
        if db.scalar(select(PlanExecutionRecord).where(PlanExecutionRecord.execution_id == request_id)) is not None:
            raise HTTPException(status_code=409, detail="Plan executions must report results through the plan step-result endpoint")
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
                content=(
                    f"客户端报告动作 {state.last_action} 状态为 {update.status}，"
                    "尚未经过独立验证。"
                ),
                importance=memory_importance,
                confidence=0.35,
                source="client_reported_action_execution",
                occurred_at=event_time,
                expires_at=event_time + timedelta(days=30),
                context={
                    "action": state.last_action,
                    "execution_id": request_id,
                    "status": update.status,
                    "reported_status": update.status,
                    "verification_status": "not_verified",
                    "reporter": "authenticated_client",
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
        caller_id = current_user_id.get()
        if state.owner_user_id is not None and caller_id != state.owner_user_id:
            raise HTTPException(status_code=403, detail="Only the owning account may change life controls")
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
        caller_id = current_user_id.get()
        if state.owner_user_id is not None and caller_id != state.owner_user_id:
            raise HTTPException(status_code=403, detail="Only the owning account may reset this life")
        active_plan_execution = db.scalar(select(PlanExecutionRecord).where(
            PlanExecutionRecord.execution_id == state.execution_id,
            PlanExecutionRecord.status == "running",
        )) if state.execution_id else None
        if active_plan_execution is not None:
            raise HTTPException(status_code=409, detail="Stop or finish the active plan execution before resetting")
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



@app.post("/api/v1/life/{entity_id}/media")
async def upload_perception_image(
    entity_id: str,
    file: UploadFile = File(...),
    source: str = Form(..., min_length=1, max_length=116),
    captured_at: str = Form(..., min_length=1, max_length=64),
    consent_granted: bool = Form(...),
):
    """Accept an explicitly consented image into short-lived process memory only."""
    if consent_granted is not True:
        raise HTTPException(status_code=403, detail="Explicit media consent is required")
    if not source.strip():
        raise HTTPException(status_code=422, detail="A non-empty capture source is required")
    try:
        timestamp = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("timezone required")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="captured_at must be an ISO-8601 timestamp with timezone") from exc

    with SessionLocal() as db:
        _get_life(db, entity_id)

    try:
        content, detected_mime = await read_validated_image(file)
        item = store_temporary_media(
            entity_id=entity_id,
            content=content,
            mime_type=detected_mime,
            source=source.strip(),
            captured_at=timestamp,
        )
    except MediaValidationError as exc:
        status_code = 413 if "8 MiB" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    return {
        "media_ref": item.media_ref,
        "entity_id": item.entity_id,
        "modality": "image",
        "mime_type": item.mime_type,
        "size_bytes": item.size_bytes,
        "source": item.source,
        "captured_at": item.captured_at.isoformat(),
        "expires_at": item.expires_at.isoformat(),
        "retention": "ephemeral_memory_only",
        "uploaded_media_is_in_long_term_memory": False,
    }


@app.post("/api/v1/life/{entity_id}/media/audio")
async def upload_perception_audio(
    entity_id: str,
    file: UploadFile = File(...),
    source: str = Form(..., min_length=1, max_length=116),
    captured_at: str = Form(..., min_length=1, max_length=64),
    consent_granted: bool = Form(...),
):
    """Accept explicitly consented, strictly validated PCM WAV in short-lived memory."""
    if consent_granted is not True:
        raise HTTPException(status_code=403, detail="Explicit media consent is required")
    if not source.strip():
        raise HTTPException(status_code=422, detail="A non-empty capture source is required")
    try:
        timestamp = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("timezone required")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="captured_at must be an ISO-8601 timestamp with timezone") from exc
    with SessionLocal() as db:
        _get_life(db, entity_id)
    try:
        content, detected_mime = await read_validated_audio(file)
        duration_ms = validated_audio_duration_ms(content)
        item = store_temporary_media(
            entity_id=entity_id,
            content=content,
            mime_type=detected_mime,
            source=source.strip(),
            captured_at=timestamp,
        )
    except MediaValidationError as exc:
        status_code = 413 if "8 MiB" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {
        "media_ref": item.media_ref,
        "entity_id": item.entity_id,
        "modality": "audio",
        "mime_type": item.mime_type,
        "size_bytes": item.size_bytes,
        "duration_ms": duration_ms,
        "source": item.source,
        "captured_at": item.captured_at.isoformat(),
        "expires_at": item.expires_at.isoformat(),
        "retention": "ephemeral_memory_only",
        "uploaded_media_is_in_long_term_memory": False,
    }


@app.delete("/api/v1/life/{entity_id}/media/{media_ref}")
def revoke_perception_image(entity_id: str, media_ref: str):
    """Allow the owner to discard an unconsumed temporary image before its TTL."""
    with SessionLocal() as db:
        _get_life(db, entity_id)
    if not discard_temporary_media(entity_id=entity_id, media_ref=media_ref):
        raise HTTPException(status_code=404, detail="Temporary media not found")
    return {"status": "discarded", "media_ref": media_ref, "retained": False}


@app.post("/api/v1/life/{entity_id}/media/{media_ref}/perceive")
async def perceive_temporary_image(entity_id: str, media_ref: str):
    """Consume one explicitly uploaded image, run a declared vision model, and store evidence."""
    with SessionLocal() as db:
        _get_life(db, entity_id)

    raw_models = os.getenv("AI_AGENT_MODELS_JSON", "").strip()
    try:
        role_models = json.loads(raw_models) if raw_models else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=503, detail="AI_AGENT_MODELS_JSON must be valid JSON") from exc
    model = role_models.get("perception") if isinstance(role_models, dict) else None
    if not isinstance(model, str) or not model:
        raise HTTPException(status_code=503, detail="A perception model must be configured in AI_AGENT_MODELS_JSON")

    from .ai.media import consume_temporary_media
    media = consume_temporary_media(entity_id=entity_id, media_ref=media_ref)
    if media is None:
        raise HTTPException(status_code=404, detail="Temporary media not found or expired")

    perception_input = PerceptionInput(
        modality="audio" if media.mime_type == "audio/wav" else "image",
        media_ref=media.media_ref,
        mime_type=media.mime_type,
        captured_at=media.captured_at,
        source=media.source,
        consent_granted=True,
        size_bytes=media.size_bytes,
        duration_ms=validated_audio_duration_ms(media.content) if media.mime_type == "audio/wav" else None,
    )
    try:
        router = build_router_from_environment()
        result = await router.perceive(
            "perception",
            perception_input,
            media.content,
            model=model,
        )
    except (ModelProviderError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Configured perception provider could not process this media") from exc

    stored_ids = []
    with SessionLocal() as db:
        _get_life(db, entity_id)
        for finding in result.findings:
            record = MemoryRecord(
                memory_id=str(uuid4()),
                entity_id=entity_id,
                memory_type="episodic",
                memory_tier="long_term",
                content=finding.statement,
                importance=0.6,
                confidence=finding.confidence,
                source=f"perception:{result.provider}"[:128],
                occurred_at=media.captured_at,
                expires_at=None,
                context={
                    "schema": "digital-life.perception.v1",
                    "modality": result.modality,
                    "duration_ms": perception_input.duration_ms,
                    "media_ref": result.media_ref,
                    "source": media.source,
                    "provider": result.provider,
                    "model": result.model,
                    "finding_kind": finding.kind,
                    "uncertainty": finding.uncertainty,
                    "evidence_status": finding.evidence_status,
                    "raw_media_persisted": False,
                },
                is_archived=False,
                recall_count=0,
            )
            db.add(record)
            stored_ids.append(record.memory_id)
        db.commit()

    return {
        "media_ref": result.media_ref,
        "provider": result.provider,
        "model": result.model,
        "findings": [finding.model_dump(mode="json") for finding in result.findings],
        "memory_ids": stored_ids,
        "raw_media_persisted": False,
        "all_findings_are_verified_facts": False,
    }


_MHR_REGISTRY_ACTIONS = {"IDLE", "WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK"}
_MHR_REGISTRY_MAX_BYTES = 8 * 1024 * 1024


def _is_finite_mhr_number(value) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value)) and abs(value) <= 1_000_000_000
    except (OverflowError, ValueError):
        return False


def _validate_mhr_registry_document(source: str) -> tuple[str, dict]:
    try:
        encoded_size = len(source.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise HTTPException(status_code=422, detail="MHR action registry contains invalid Unicode") from exc
    if encoded_size > _MHR_REGISTRY_MAX_BYTES:
        raise HTTPException(status_code=413, detail="MHR action registry exceeds the 8 MiB limit")
    try:
        document = json.loads(source)
    except (TypeError, ValueError, RecursionError) as exc:
        raise HTTPException(status_code=422, detail="MHR action registry must be valid, bounded JSON") from exc
    if not isinstance(document, dict) or set(document) != {"format", "version", "modelFamily", "bindings"}:
        raise HTTPException(status_code=422, detail="MHR action registry document shape is invalid")
    model_family = document.get("modelFamily")
    bindings = document.get("bindings")
    if document.get("format") != "mhr-action-registry" or document.get("version") != 1:
        raise HTTPException(status_code=422, detail="Unsupported MHR action registry format or version")
    if not isinstance(model_family, str) or not model_family.strip() or len(model_family) > 256:
        raise HTTPException(status_code=422, detail="MHR model family is invalid")
    if not isinstance(bindings, dict) or not bindings or len(bindings) > len(_MHR_REGISTRY_ACTIONS):
        raise HTTPException(status_code=422, detail="MHR registry must contain at least one supported action binding")

    for action, binding in bindings.items():
        if action not in _MHR_REGISTRY_ACTIONS or not isinstance(binding, dict):
            raise HTTPException(status_code=422, detail="MHR registry contains an unsupported action binding")
        if set(binding) != {"action", "clipId", "modelFamily", "source", "loop", "returnToIdle", "semanticReview", "clip"}:
            raise HTTPException(status_code=422, detail=f"MHR {action} binding shape is invalid")
        if binding.get("action") != action or binding.get("modelFamily") != model_family:
            raise HTTPException(status_code=422, detail=f"MHR {action} binding identity does not match its registry")
        if (not isinstance(binding.get("clipId"), str) or not binding["clipId"].strip() or len(binding["clipId"]) > 128 or
                binding.get("source") not in {"runtime-capture", "validated-import"} or
                binding.get("loop") not in {"repeat", "once"} or
                not isinstance(binding.get("returnToIdle"), bool)):
            raise HTTPException(status_code=422, detail=f"MHR {action} binding metadata is invalid")
        review = binding.get("semanticReview")
        if (not isinstance(review, dict) or set(review) != {"status", "reviewer", "reviewedAt", "notes"} or
                review.get("status") != "human-reviewed" or
                not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip() or len(review["reviewer"]) > 128 or
                not isinstance(review.get("notes"), str) or not review["notes"].strip() or len(review["notes"]) > 2000 or
                not isinstance(review.get("reviewedAt"), str) or len(review["reviewedAt"]) > 64):
            raise HTTPException(status_code=422, detail=f"MHR {action} semantic review metadata is incomplete")
        try:
            reviewed_at = datetime.fromisoformat(review["reviewedAt"].replace("Z", "+00:00"))
            if reviewed_at.tzinfo is None or reviewed_at.utcoffset() is None:
                raise ValueError("timezone required")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"MHR {action} review timestamp must include a timezone") from exc

        clip = binding.get("clip")
        if not isinstance(clip, dict) or set(clip) != {"version", "durationMs", "keyframes"} or clip.get("version") != 1:
            raise HTTPException(status_code=422, detail=f"MHR {action} motion clip version or shape is invalid")
        duration = clip.get("durationMs")
        frames = clip.get("keyframes")
        if (not _is_finite_mhr_number(duration) or duration <= 0 or duration > 600_000 or
                not isinstance(frames, list) or len(frames) < 2 or len(frames) > 500):
            raise HTTPException(status_code=422, detail=f"MHR {action} motion clip duration or frame count is invalid")
        previous_time = -1.0
        for index, frame in enumerate(frames):
            if not isinstance(frame, dict) or set(frame) != {"timeMs", "identityCoeffs", "modelParameters", "faceExpressionCoeffs"}:
                raise HTTPException(status_code=422, detail=f"MHR {action} contains an invalid keyframe shape")
            time_ms = frame.get("timeMs")
            vectors = (
                ("identityCoeffs", 45),
                ("modelParameters", 204),
                ("faceExpressionCoeffs", 72),
            )
            if (not _is_finite_mhr_number(time_ms) or time_ms <= previous_time or time_ms < 0 or time_ms > duration or
                    (index == 0 and time_ms != 0)):
                raise HTTPException(status_code=422, detail=f"MHR {action} keyframe times must increase from zero within the clip")
            previous_time = time_ms
            for key, expected_length in vectors:
                values = frame.get(key)
                if (not isinstance(values, list) or len(values) != expected_length or
                        any(not _is_finite_mhr_number(value) for value in values)):
                    raise HTTPException(status_code=422, detail=f"MHR {action} {key} must contain {expected_length} finite numbers")
                if key == "faceExpressionCoeffs" and any(value < -1 or value > 1 for value in values):
                    raise HTTPException(status_code=422, detail=f"MHR {action} facial expression values must be within [-1, 1]")
    return model_family, document


@app.get("/api/v1/life/{entity_id}/action-registries")
def get_mhr_action_registry(entity_id: str, model_family: str = Query(min_length=1, max_length=256)):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may access action registries")
        record = db.scalar(select(MhrActionRegistryRecord).where(
            MhrActionRegistryRecord.entity_id == entity_id,
            MhrActionRegistryRecord.model_family == model_family,
        ))
        if record is None:
            raise HTTPException(status_code=404, detail="MHR action registry not found")
        return {
            "registry_id": record.registry_id,
            "entity_id": record.entity_id,
            "model_family": record.model_family,
            "document": record.document,
            "revision": record.revision,
            "updated_at": record.updated_at,
            "updated_by": record.updated_by,
        }


@app.put("/api/v1/life/{entity_id}/action-registries")
def put_mhr_action_registry(entity_id: str, payload: MhrActionRegistryWrite):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    model_family, _ = _validate_mhr_registry_document(payload.document)
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may update action registries")
        record = db.scalar(select(MhrActionRegistryRecord).where(
            MhrActionRegistryRecord.entity_id == entity_id,
            MhrActionRegistryRecord.model_family == model_family,
        ).with_for_update())
        if record is None:
            if payload.expected_revision != 0:
                raise HTTPException(status_code=409, detail="Action registry revision is stale; expected revision 0 for creation")
            record = MhrActionRegistryRecord(
                registry_id=str(uuid4()),
                entity_id=entity_id,
                model_family=model_family,
                document=payload.document,
                revision=1,
                updated_by=owner_id,
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            db.add(record)
        else:
            if payload.expected_revision != record.revision:
                raise HTTPException(status_code=409, detail="Action registry revision is stale")
            record.document = payload.document
            record.revision += 1
            record.updated_by = owner_id
            record.updated_at = utc_now()
        db.commit()
        db.refresh(record)
        return {
            "registry_id": record.registry_id,
            "entity_id": record.entity_id,
            "model_family": record.model_family,
            "revision": record.revision,
            "updated_at": record.updated_at,
            "updated_by": record.updated_by,
            "document_saved": True,
            "executable_content_stored": False,
        }


@app.post("/api/v1/life/{entity_id}/simulations")
def create_life_simulation(entity_id: str, payload: SimulationCreateRequest):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        try:
            return create_simulation(
                db, entity_id=entity_id, scene_name=payload.scene_name,
                seed=payload.seed, world_state=payload.world_state,
            )
        except SimulationWorldError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/life/{entity_id}/simulations")
def list_life_simulations(entity_id: str, limit: int = Query(default=20, ge=1, le=100)):
    """读取当前生命拥有的沙盒场景，按最近更新时间倒序返回。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        records = db.scalars(
            select(SimulationSessionRecord)
            .where(SimulationSessionRecord.entity_id == entity_id)
            .order_by(SimulationSessionRecord.updated_at.desc())
            .limit(limit)
        ).all()
        return [{
            "simulation_id": item.simulation_id, "entity_id": item.entity_id,
            "scene_name": item.scene_name, "status": item.status, "seed": item.seed,
            "world_state": item.world_state, "created_at": item.created_at,
            "updated_at": item.updated_at,
        } for item in records]


@app.get("/api/v1/life/{entity_id}/simulations/{simulation_id}/world")
def read_life_simulation_world(entity_id: str, simulation_id: str):
    """读取场景、活动物体、近期观察与时间步进记录，严格限定生命归属。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        objects = db.scalars(
            select(WorldObjectRecord)
            .where(WorldObjectRecord.simulation_id == simulation_id, WorldObjectRecord.entity_id == entity_id)
            .order_by(WorldObjectRecord.created_at)
        ).all()
        observations = db.scalars(
            select(WorldObservationRecord)
            .where(WorldObservationRecord.simulation_id == simulation_id, WorldObservationRecord.entity_id == entity_id)
            .order_by(WorldObservationRecord.created_at.desc())
            .limit(50)
        ).all()
        tracks = db.scalars(
            select(WorldObjectTrackRecord)
            .where(WorldObjectTrackRecord.simulation_id == simulation_id, WorldObjectTrackRecord.entity_id == entity_id)
            .order_by(WorldObjectTrackRecord.updated_at.desc())
            .limit(200)
        ).all()
        # GET performs an idempotent reconciliation: stale camera evidence must not
        # keep an object visible forever when a camera has disconnected silently.
        reconciled = False
        for tracked_object_id in {item.object_id for item in tracks}:
            result = reconcile_world_object_track_visibility(
                db, entity_id=entity_id, simulation_id=simulation_id,
                object_id=tracked_object_id,
            )
            reconciled = reconciled or result["visibility_changed"]
        if reconciled:
            db.commit()
        cameras = db.scalars(
            select(CameraCalibrationRecord)
            .where(CameraCalibrationRecord.simulation_id == simulation_id, CameraCalibrationRecord.entity_id == entity_id)
            .order_by(CameraCalibrationRecord.source_id)
        ).all()
        camera_heartbeats = db.scalars(
            select(CameraSourceHeartbeatRecord)
            .where(CameraSourceHeartbeatRecord.simulation_id == simulation_id, CameraSourceHeartbeatRecord.entity_id == entity_id)
            .order_by(CameraSourceHeartbeatRecord.source_id)
        ).all()
        ticks = db.scalars(
            select(SimulationTickRecord)
            .where(SimulationTickRecord.simulation_id == simulation_id, SimulationTickRecord.entity_id == entity_id)
            .order_by(SimulationTickRecord.tick_index.desc())
            .limit(20)
        ).all()
        return {
            "simulation": {
                "simulation_id": session.simulation_id, "entity_id": session.entity_id,
                "scene_name": session.scene_name, "status": session.status,
                "seed": session.seed, "world_state": session.world_state,
                "created_at": session.created_at, "updated_at": session.updated_at,
            },
            "objects": [{
                "object_id": item.object_id, "kind": item.kind, "name": item.name,
                "properties": item.properties, "position": item.position, "is_active": item.is_active,
                "revision": item.revision, "is_visible": item.is_visible,
                "last_observed_at": item.last_observed_at,
                "last_observation_confidence": item.last_observation_confidence,
            } for item in objects],
            "observations": [{
                "observation_id": item.observation_id, "observation_type": item.observation_type,
                "subject_object_id": item.subject_object_id, "payload": item.payload,
                "observed_at": item.observed_at,
            } for item in observations],
            "camera_sources": [{
                **_camera_heartbeat_snapshot(item),
            } for item in camera_heartbeats],
            "cameras": [{
                "camera_id": item.camera_id, "source_id": item.source_id,
                "revision": item.revision, "image_width": item.image_width,
                "image_height": item.image_height, "intrinsics": item.intrinsics,
                "camera_to_world": item.camera_to_world,
                "distortion_model": item.distortion_model,
                "distortion_coefficients": item.distortion_coefficients,
                "calibration_status": item.calibration_status,
                "physical_calibration_verified": False,
                "updated_at": item.updated_at,
            } for item in cameras],
            "tracks": [{
                "track_record_id": item.track_record_id,
                "object_id": item.object_id,
                "source_id": item.source_id,
                "track_id": item.track_id,
                "status": item.status,
                "last_frame_sequence": item.last_frame_sequence,
                "consecutive_misses": item.consecutive_misses,
                "confidence": item.confidence,
                "last_seen_at": item.last_seen_at,
                "last_observed_at": item.last_observed_at,
                **world_track_evidence_snapshot(item),
                "updated_at": item.updated_at,
            } for item in tracks],
            "ticks": [{
                "tick_id": item.tick_id, "tick_index": item.tick_index,
                "delta_seconds": item.delta_seconds, "object_updates": item.object_updates,
                "collisions": item.collisions, "created_at": item.created_at,
            } for item in ticks],
        }


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/ticks")
def advance_life_simulation(entity_id: str, simulation_id: str, payload: SimulationTickRequest):
    """推进一个有界时间步，并持久化物体运动、碰撞和时间状态。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        if session.status != "running":
            raise HTTPException(status_code=409, detail="Simulation must be running to advance a time step")
        try:
            return step_simulation(
                db, entity_id=entity_id, simulation_id=simulation_id,
                delta_seconds=payload.delta_seconds,
            )
        except SimulationWorldError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.patch("/api/v1/life/{entity_id}/simulations/{simulation_id}/status")
def update_life_simulation_status(entity_id: str, simulation_id: str, payload: SimulationStatusRequest):
    """按沙盒状态机暂停、恢复或结束场景。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        try:
            return set_simulation_status(
                db, entity_id=entity_id, simulation_id=simulation_id, status=payload.status,
            )
        except SimulationWorldError as exc:
            status_code = 404 if "not found for this life" in str(exc) else 409 if "Invalid simulation transition" in str(exc) else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/objects")
def create_life_world_object(
    entity_id: str, simulation_id: str, payload: WorldObjectCreateRequest,
):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        try:
            return add_world_object(
                db, entity_id=entity_id, simulation_id=simulation_id,
                kind=payload.kind, name=payload.name,
                properties=payload.properties, position=payload.position,
            )
        except SimulationWorldError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/observations")
def create_simulation_observation(
    entity_id: str,
    simulation_id: str,
    payload: SimulationObservationCreateRequest,
):
    """保存带有模拟会话归属校验的环境观察。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        try:
            return record_simulation_observation(
                db,
                entity_id=entity_id,
                simulation_id=simulation_id,
                observation_type=payload.observation_type,
                payload=payload.payload,
                subject_object_id=payload.subject_object_id,
                observed_at=payload.observed_at,
                external_observation_id=payload.external_observation_id,
            )
        except SimulationWorldError as exc:
            status_code = 409 if (
                "running simulation" in str(exc)
                or "transition" in str(exc)
                or "already used with different observation content" in str(exc)
            ) else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc




_CAMERA_HEARTBEAT_TTL_SECONDS = 15.0


def _touch_camera_source_heartbeat(db, *, entity_id: str, simulation_id: str, source_id: str):
    now = utc_now()
    record = db.scalar(select(CameraSourceHeartbeatRecord).where(
        CameraSourceHeartbeatRecord.simulation_id == simulation_id,
        CameraSourceHeartbeatRecord.source_id == source_id,
    ).with_for_update())
    if record is None:
        record = CameraSourceHeartbeatRecord(
            heartbeat_id=str(uuid4()), entity_id=entity_id,
            simulation_id=simulation_id, source_id=source_id,
            last_heartbeat_at=now, created_at=now, updated_at=now,
        )
        db.add(record)
    else:
        if record.entity_id != entity_id:
            raise HTTPException(status_code=409, detail="Camera source identity is bound to another life")
        record.last_heartbeat_at = now
        record.updated_at = now
    return record


def _camera_heartbeat_snapshot(record, *, now=None):
    current = now or utc_now()
    observed = record.last_heartbeat_at
    if observed.tzinfo is None or observed.utcoffset() is None:
        observed = observed.replace(tzinfo=timezone.utc)
    age = (current - observed.astimezone(timezone.utc)).total_seconds()
    online = -60.0 <= age <= _CAMERA_HEARTBEAT_TTL_SECONDS
    return {
        "heartbeat_id": record.heartbeat_id,
        "source_id": record.source_id,
        "status": "online" if online else "offline",
        "is_online": online,
        "last_heartbeat_at": record.last_heartbeat_at,
        "heartbeat_age_seconds": round(age, 6),
        "offline_after_seconds": _CAMERA_HEARTBEAT_TTL_SECONDS,
        "clock_sync": {
            "status": "synchronized" if record.last_sync_id and record.clock_synced_at else "unsynchronized",
            "sync_id": record.last_sync_id,
            "offset_ms": record.clock_offset_ms,
            "round_trip_ms": record.clock_round_trip_ms,
            "measured_at": record.clock_synced_at,
            "valid_for_seconds": 60.0,
        },
    }


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/heartbeat")
def heartbeat_simulation_camera_source(entity_id: str, simulation_id: str, payload: CameraHeartbeatRequest):
    """记录相机进程心跳；在线状态由服务端 15 秒 TTL 推导。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        record = _touch_camera_source_heartbeat(
            db, entity_id=entity_id, simulation_id=simulation_id,
            source_id=payload.source_id.strip(),
        )
        db.commit()
        db.refresh(record)
        return _camera_heartbeat_snapshot(record)


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/clock-sync/begin")
def begin_simulation_camera_clock_sync(entity_id: str, simulation_id: str, payload: CameraClockSyncBeginRequest):
    """启动双向时钟测量；接收时间在数据库操作前采样，发送时间在持久化后采样。"""
    # 尽可能靠近路由处理入口采样 t2，避免把身份查询和心跳数据库耗时排除在服务端处理时间之外。
    server_received_at = utc_now()
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        source_id = payload.source_id.strip()
        record = _touch_camera_source_heartbeat(
            db, entity_id=entity_id, simulation_id=simulation_id, source_id=source_id,
        )
        sync_id = str(uuid4())
        record.pending_sync_id = sync_id
        record.pending_server_received_at = server_received_at
        record.pending_server_sent_at = None
        record.updated_at = utc_now()
        # 先持久化本次交换及 t2，再采样 t3；避免把前置数据库工作误算为网络传输。
        db.commit()
        server_sent_at = utc_now()
        record.pending_server_sent_at = server_sent_at
        record.updated_at = server_sent_at
        db.commit()
        return {
            "sync_id": sync_id, "source_id": source_id,
            "server_received_at": server_received_at, "server_sent_at": server_sent_at,
            "completion_window_seconds": 30.0, "measurement": "ntp_four_timestamp",
        }


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/clock-sync/complete")
def complete_simulation_camera_clock_sync(
    entity_id: str, simulation_id: str, payload: CameraClockSyncCompleteRequest,
):
    """使用 NTP 四时间戳计算客户端时钟相对服务端的偏差和往返延迟。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        record = db.scalar(select(CameraSourceHeartbeatRecord).where(
            CameraSourceHeartbeatRecord.simulation_id == simulation_id,
            CameraSourceHeartbeatRecord.entity_id == entity_id,
            CameraSourceHeartbeatRecord.source_id == payload.source_id.strip(),
        ).with_for_update())
        if record is None or record.pending_sync_id != payload.sync_id:
            raise HTTPException(status_code=409, detail="Clock sync exchange is missing, expired, or superseded")
        server_received_at = record.pending_server_received_at
        server_sent_at = record.pending_server_sent_at
        if server_received_at is None or server_sent_at is None:
            raise HTTPException(status_code=409, detail="Clock sync exchange has no server timestamps")
        if server_received_at.tzinfo is None or server_received_at.utcoffset() is None:
            server_received_at = server_received_at.replace(tzinfo=timezone.utc)
        if server_sent_at.tzinfo is None or server_sent_at.utcoffset() is None:
            server_sent_at = server_sent_at.replace(tzinfo=timezone.utc)
        now = utc_now()
        received_utc = payload.client_received_at.astimezone(timezone.utc)
        sent_utc = payload.client_sent_at.astimezone(timezone.utc)
        exchange_age_seconds = (now - server_received_at).total_seconds()
        if exchange_age_seconds < -5 or exchange_age_seconds > 30:
            raise HTTPException(status_code=409, detail="Clock sync exchange is expired or has a future server timestamp")
        client_elapsed_ms = (received_utc - sent_utc).total_seconds() * 1000.0
        server_processing_ms = (server_sent_at - server_received_at).total_seconds() * 1000.0
        if not math.isfinite(server_processing_ms) or server_processing_ms < 0 or server_processing_ms > 10000:
            raise HTTPException(status_code=409, detail="Clock sync server processing interval is invalid")
        round_trip_ms = client_elapsed_ms - server_processing_ms
        if client_elapsed_ms < 0 or client_elapsed_ms > 10000:
            raise HTTPException(status_code=422, detail="Client clock exchange duration is invalid")
        if not math.isfinite(round_trip_ms) or round_trip_ms < 0 or round_trip_ms > 2000:
            raise HTTPException(status_code=422, detail="Clock sync network delay must be between 0 and 2000 ms")
        offset_ms = (
            (server_received_at - sent_utc).total_seconds()
            + (server_sent_at - received_utc).total_seconds()
        ) * 500.0
        if not math.isfinite(offset_ms) or abs(offset_ms) > 300000:
            raise HTTPException(status_code=422, detail="Measured camera clock offset exceeds five minutes")
        record.last_sync_id = payload.sync_id
        record.clock_offset_ms = round(offset_ms, 6)
        record.clock_round_trip_ms = round(round_trip_ms, 6)
        record.clock_synced_at = now
        record.pending_sync_id = None
        record.pending_server_received_at = None
        record.pending_server_sent_at = None
        record.last_heartbeat_at = now
        record.updated_at = now
        db.commit()
        return {
            "source_id": record.source_id, "sync_id": record.last_sync_id,
            "status": "synchronized", "clock_offset_ms": record.clock_offset_ms,
            "round_trip_ms": record.clock_round_trip_ms, "clock_synced_at": record.clock_synced_at,
            "valid_for_seconds": 60.0,
            "formula": "server_time = client_time + clock_offset_ms",
        }


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/tracks")
def update_simulation_world_track(
    entity_id: str, simulation_id: str, payload: WorldTrackUpdateRequest,
):
    """接收视觉跟踪器的显式轨迹证据；不在 API 内推断图像或三维位置。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        try:
            aligned_observed_at = payload.observed_at
            timestamp_alignment = {
                "status": "server_clock_assumed" if payload.clock_sync_id is None else "synchronized",
                "clock_sync_id": payload.clock_sync_id,
                "applied_offset_ms": 0.0,
            }
            if payload.clock_sync_id is not None:
                if aligned_observed_at is None:
                    raise HTTPException(status_code=422, detail="observed_at is required when clock_sync_id is supplied")
                clock_record = db.scalar(select(CameraSourceHeartbeatRecord).where(
                    CameraSourceHeartbeatRecord.simulation_id == simulation_id,
                    CameraSourceHeartbeatRecord.entity_id == entity_id,
                    CameraSourceHeartbeatRecord.source_id == payload.source_id.strip(),
                ).with_for_update())
                sync_age_seconds = None
                if clock_record is not None and clock_record.clock_synced_at is not None:
                    measured_at = clock_record.clock_synced_at
                    if measured_at.tzinfo is None or measured_at.utcoffset() is None:
                        measured_at = measured_at.replace(tzinfo=timezone.utc)
                    sync_age_seconds = (utc_now() - measured_at.astimezone(timezone.utc)).total_seconds()
                if (
                    clock_record is None
                    or clock_record.last_sync_id != payload.clock_sync_id
                    or clock_record.clock_offset_ms is None
                    or clock_record.clock_round_trip_ms is None
                    or sync_age_seconds is None
                    or sync_age_seconds < -5
                    or sync_age_seconds > 60
                    or clock_record.clock_round_trip_ms > 2000
                ):
                    raise HTTPException(status_code=409, detail="A recent valid clock synchronization is required")
                applied_offset = clock_record.clock_offset_ms
                aligned_observed_at = aligned_observed_at.astimezone(timezone.utc) + timedelta(milliseconds=applied_offset)
                timestamp_alignment = {
                    "status": "synchronized", "clock_sync_id": payload.clock_sync_id,
                    "applied_offset_ms": applied_offset,
                    "round_trip_ms": clock_record.clock_round_trip_ms,
                }
            result = update_world_track(
                db,
                entity_id=entity_id,
                simulation_id=simulation_id,
                object_id=payload.object_id,
                source_id=payload.source_id,
                track_id=payload.track_id,
                frame_sequence=payload.frame_sequence,
                detection_state=payload.detection_state,
                confidence=payload.confidence,
                observed_at=aligned_observed_at,
            )
            result["timestamp_alignment"] = timestamp_alignment
            _touch_camera_source_heartbeat(
                db, entity_id=entity_id, simulation_id=simulation_id,
                source_id=payload.source_id,
            )
            db.commit()
            return result
        except SimulationWorldError as exc:
            status_code = 409 if any(token in str(exc) for token in (
                "running simulation", "already bound", "reused with different",
                "Out-of-order", "first be established",
            )) else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/calibration")
def save_simulation_camera_calibration(entity_id: str, simulation_id: str, payload: CameraCalibrationRequest):
    """保存显式相机标定；几何格式通过校验不代表物理标定真实准确。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        try:
            normalized = validate_camera_calibration(
                image_width=payload.image_width, image_height=payload.image_height,
                intrinsics=payload.intrinsics, camera_to_world=payload.camera_to_world,
                distortion_model=payload.distortion_model,
                distortion_coefficients=payload.distortion_coefficients,
            )
        except CameraGeometryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        record = db.scalar(select(CameraCalibrationRecord).where(
            CameraCalibrationRecord.simulation_id == simulation_id,
            CameraCalibrationRecord.entity_id == entity_id,
            CameraCalibrationRecord.source_id == payload.source_id,
        ))
        revision = record.revision if record is not None else 0
        if payload.expected_revision != revision:
            raise HTTPException(status_code=409, detail="Camera calibration revision conflict")
        if record is None:
            record = CameraCalibrationRecord(
                camera_id=str(uuid4()), simulation_id=simulation_id, entity_id=entity_id,
                source_id=payload.source_id, revision=1,
                image_width=payload.image_width, image_height=payload.image_height,
                intrinsics=normalized["intrinsics"], camera_to_world=normalized["camera_to_world"],
                distortion_model=normalized["distortion_model"],
                distortion_coefficients=normalized["distortion_coefficients"],
                calibration_status="geometry_validated_unverified",
            )
            db.add(record)
        else:
            record.revision += 1
            record.image_width, record.image_height = payload.image_width, payload.image_height
            record.intrinsics, record.camera_to_world = normalized["intrinsics"], normalized["camera_to_world"]
            record.distortion_model = normalized["distortion_model"]
            record.distortion_coefficients = normalized["distortion_coefficients"]
            record.calibration_status = "geometry_validated_unverified"
            record.updated_at = utc_now()
        db.commit()
        db.refresh(record)
        return {
            "camera_id": record.camera_id, "source_id": record.source_id,
            "revision": record.revision, "image_width": record.image_width,
            "image_height": record.image_height, "intrinsics": record.intrinsics,
            "camera_to_world": record.camera_to_world,
            "distortion_model": record.distortion_model,
            "distortion_coefficients": record.distortion_coefficients,
            "calibration_status": record.calibration_status,
            "physical_calibration_verified": False,
        }


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/{source_id}/quality")
def evaluate_simulation_camera_quality(entity_id: str, simulation_id: str, source_id: str, payload: CameraCalibrationQualityRequest):
    """使用外部参考世界点和图像测量点计算重投影误差；不修改标定或认证物理真实性。"""
    if source_id != payload.source_id:
        raise HTTPException(status_code=422, detail="Path source_id must match payload source_id")
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        camera = db.scalar(select(CameraCalibrationRecord).where(
            CameraCalibrationRecord.simulation_id == simulation_id,
            CameraCalibrationRecord.entity_id == entity_id,
            CameraCalibrationRecord.source_id == source_id,
        ))
        if camera is None:
            raise HTTPException(status_code=404, detail="Camera calibration not found")
        if payload.expected_revision != camera.revision:
            raise HTTPException(status_code=409, detail="Camera calibration revision conflict")
        try:
            report = evaluate_reprojection_quality(
                samples=payload.samples, intrinsics=camera.intrinsics,
                camera_to_world=camera.camera_to_world,
                distortion_model=camera.distortion_model,
                distortion_coefficients=camera.distortion_coefficients,
                max_rmse_px=payload.max_rmse_px,
                max_p95_px=payload.max_p95_px,
            )
        except CameraGeometryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "source_id": camera.source_id,
            "calibration_revision": camera.revision,
            **report,
        }


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/project-world-point")
def project_world_point_across_cameras(entity_id: str, simulation_id: str, payload: WorldPointProjectionRequest):
    """将同一世界坐标点投影到该模拟中所有已登记摄像头的图像平面。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        cameras = db.scalars(select(CameraCalibrationRecord).where(
            CameraCalibrationRecord.simulation_id == simulation_id,
            CameraCalibrationRecord.entity_id == entity_id,
        ).order_by(CameraCalibrationRecord.source_id)).all()
        projections = []
        for camera in cameras:
            try:
                pixel = project_world_point_to_camera_pixel(
                    payload.world_point,
                    intrinsics=camera.intrinsics,
                    camera_to_world=camera.camera_to_world,
                    distortion_model=camera.distortion_model,
                    distortion_coefficients=camera.distortion_coefficients,
                )
            except CameraGeometryError as exc:
                # A point behind one camera is a per-camera visibility result,
                # not a reason to discard valid projections from other cameras.
                projections.append({
                    "source_id": camera.source_id,
                    "calibration_revision": camera.revision,
                    "projection": None,
                    "in_frame": False,
                    "reason": str(exc),
                    "physical_calibration_verified": False,
                })
                continue
            in_frame = 0 <= pixel["u"] < camera.image_width and 0 <= pixel["v"] < camera.image_height
            projections.append({
                "source_id": camera.source_id,
                "calibration_revision": camera.revision,
                "projection": pixel,
                "in_frame": in_frame,
                "reason": None if in_frame else "projected_point_outside_image",
                "physical_calibration_verified": False,
            })
        return {
            "world_point": payload.world_point,
            "projection_count": len(projections),
            "projections": projections,
            "triangulation_performed": False,
            "physical_calibration_verified": False,
        }


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/triangulate")
def triangulate_simulation_camera_landmark(
    entity_id: str, simulation_id: str, payload: CameraTriangulationRequest,
):
    """以同步后的多相机同名关键点估计三维位置；结果不直接写入世界状态。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        if session.status != "running":
            raise HTTPException(status_code=409, detail="A running simulation is required for camera triangulation")
        now = utc_now()
        prepared = []
        aligned_times = []
        synchronization = []
        round_trip_delays = []
        for observation in payload.observations:
            source_id = observation.source_id.strip()
            heartbeat = db.scalar(select(CameraSourceHeartbeatRecord).where(
                CameraSourceHeartbeatRecord.simulation_id == simulation_id,
                CameraSourceHeartbeatRecord.entity_id == entity_id,
                CameraSourceHeartbeatRecord.source_id == source_id,
            ).with_for_update())
            if heartbeat is None:
                raise HTTPException(status_code=409, detail=f"Camera source {source_id} has no heartbeat or clock synchronization")
            heartbeat_status = _camera_heartbeat_snapshot(heartbeat, now=now)
            if not heartbeat_status["is_online"]:
                raise HTTPException(status_code=409, detail=f"Camera source {source_id} is offline")
            measured_at = heartbeat.clock_synced_at
            if measured_at is not None and (measured_at.tzinfo is None or measured_at.utcoffset() is None):
                measured_at = measured_at.replace(tzinfo=timezone.utc)
            sync_age = (now - measured_at.astimezone(timezone.utc)).total_seconds() if measured_at is not None else None
            if (
                heartbeat.last_sync_id != observation.clock_sync_id
                or heartbeat.clock_offset_ms is None
                or heartbeat.clock_round_trip_ms is None
                or sync_age is None
                or sync_age < -5
                or sync_age > 60
                or not math.isfinite(heartbeat.clock_round_trip_ms)
                or heartbeat.clock_round_trip_ms < 0
                or heartbeat.clock_round_trip_ms > 2000
            ):
                raise HTTPException(status_code=409, detail=f"Camera source {source_id} clock synchronization is missing, stale, or invalid")
            calibration = db.scalar(select(CameraCalibrationRecord).where(
                CameraCalibrationRecord.simulation_id == simulation_id,
                CameraCalibrationRecord.entity_id == entity_id,
                CameraCalibrationRecord.source_id == source_id,
            ))
            if calibration is None:
                raise HTTPException(status_code=409, detail=f"Camera source {source_id} has no calibration")
            if calibration.revision != observation.calibration_revision:
                raise HTTPException(status_code=409, detail=f"Camera source {source_id} calibration revision is stale")
            if calibration.calibration_status != "geometry_validated_unverified":
                raise HTTPException(status_code=409, detail=f"Camera source {source_id} calibration status is not eligible")
            aligned_at = observation.observed_at.astimezone(timezone.utc) + timedelta(
                milliseconds=heartbeat.clock_offset_ms,
            )
            age_seconds = (now - aligned_at).total_seconds()
            if age_seconds < -60 or age_seconds > 300:
                raise HTTPException(status_code=422, detail=f"Camera source {source_id} frame timestamp is outside the accepted window")
            aligned_times.append(aligned_at)
            prepared.append({
                "source_id": source_id,
                "observed_pixel": observation.observed_pixel,
                "calibration": {
                    "image_width": calibration.image_width,
                    "image_height": calibration.image_height,
                    "intrinsics": calibration.intrinsics,
                    "camera_to_world": calibration.camera_to_world,
                    "distortion_model": calibration.distortion_model,
                    "distortion_coefficients": calibration.distortion_coefficients,
                },
            })
            round_trip_delays.append(float(heartbeat.clock_round_trip_ms))
            synchronization.append({
                "source_id": source_id,
                "clock_sync_id": heartbeat.last_sync_id,
                "clock_offset_ms": heartbeat.clock_offset_ms,
                "round_trip_ms": heartbeat.clock_round_trip_ms,
                "clock_sync_age_seconds": round(sync_age, 6),
                "calibration_revision": calibration.revision,
                "aligned_observed_at": aligned_at,
            })
        skew_ms = (max(aligned_times) - min(aligned_times)).total_seconds() * 1000.0
        # A four-timestamp offset estimate has at least half-RTT uncertainty.
        # Bound the pairwise camera-clock uncertainty before accepting a frame bundle.
        clock_uncertainty_ms = max(
            (round_trip_delays[left] + round_trip_delays[right]) / 2.0
            for left in range(len(round_trip_delays))
            for right in range(left + 1, len(round_trip_delays))
        )
        conservative_skew_ms = skew_ms + clock_uncertainty_ms
        if conservative_skew_ms > payload.max_time_skew_ms:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Conservative aligned camera time skew {conservative_skew_ms:.3f} ms "
                    f"(observed {skew_ms:.3f} ms plus clock uncertainty {clock_uncertainty_ms:.3f} ms) "
                    f"exceeds {payload.max_time_skew_ms:.3f} ms"
                ),
            )
        try:
            estimate = triangulate_camera_observations(
                prepared,
                max_reprojection_error_px=payload.max_reprojection_error_px,
                min_parallax_angle_deg=payload.min_parallax_angle_deg,
            )
        except CameraGeometryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "schema": "digital-life.camera-triangulation.v1",
            "landmark_id": payload.landmark_id,
            "status": "estimated_unverified",
            "triangulated_point": estimate["position_m"],
            "camera_count": estimate["camera_count"],
            "max_parallax_angle_deg": estimate["max_parallax_angle_deg"],
            "mean_reprojection_error_px": estimate["mean_reprojection_error_px"],
            "max_reprojection_error_px": estimate["max_reprojection_error_px"],
            "per_camera": estimate["per_camera"],
            "aligned_frame_time_skew_ms": skew_ms,
            "clock_uncertainty_bound_ms": clock_uncertainty_ms,
            "conservative_frame_time_skew_ms": conservative_skew_ms,
            "max_allowed_time_skew_ms": payload.max_time_skew_ms,
            "synchronization": synchronization,
            "triangulation_method": estimate["triangulation_method"],
            "triangulation_performed": True,
            "physical_calibration_verified": False,
            "world_state_updated": False,
            "limitations": [
                "同名关键点跨相机的语义对应关系由外部检测/匹配器提供，服务端不会自行识别。",
                "相机标定仅通过几何格式校验，尚未通过真实标定板和独立物理验证。",
                "结果是未认证的几何估计，不会自动更新世界对象或人体骨架。",
            ],
        }




@app.get("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/pose-landmarks/{landmark_id}/latest")
def triangulate_latest_camera_pose_landmark(
    entity_id: str, simulation_id: str, landmark_id: str,
    max_time_skew_ms: float = Query(default=20.0, gt=0, le=100),
):
    """从已保存的姿态帧中自动选择最新可同步的同名关键点并尝试三角测量。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        if session.status != "running":
            raise HTTPException(status_code=409, detail="A running simulation is required for camera triangulation")
        now = utc_now()
        records = db.scalars(
            select(WorldObservationRecord).where(
                WorldObservationRecord.simulation_id == simulation_id,
                WorldObservationRecord.entity_id == entity_id,
                WorldObservationRecord.observation_type == "visual",
            ).order_by(WorldObservationRecord.created_at.desc()).limit(1000)
        ).all()
        sources = {
            str(record.payload.get("source_id")).strip()
            for record in records
            if isinstance(record.payload, dict)
            and record.payload.get("schema") == "my-digital-life.pose-landmarks-2d.v1"
            and isinstance(record.payload.get("source_id"), str)
        }
        heartbeats = {
            item.source_id: item
            for item in db.scalars(select(CameraSourceHeartbeatRecord).where(
                CameraSourceHeartbeatRecord.simulation_id == simulation_id,
                CameraSourceHeartbeatRecord.entity_id == entity_id,
                CameraSourceHeartbeatRecord.source_id.in_(sources or {"__no_camera_sources__"}),
            )).all()
        }
        calibrations = {
            item.source_id: item
            for item in db.scalars(select(CameraCalibrationRecord).where(
                CameraCalibrationRecord.simulation_id == simulation_id,
                CameraCalibrationRecord.entity_id == entity_id,
                CameraCalibrationRecord.source_id.in_(sources or {"__no_camera_sources__"}),
            )).all()
        }
        camera_states = {}
        for source_id in sources:
            heartbeat = heartbeats.get(source_id)
            calibration = calibrations.get(source_id)
            if heartbeat is None or calibration is None:
                continue
            heartbeat_status = _camera_heartbeat_snapshot(heartbeat, now=now)
            camera_states[source_id] = {
                "is_online": heartbeat_status["is_online"],
                "clock_sync_id": heartbeat.last_sync_id,
                "offset_ms": heartbeat.clock_offset_ms,
                "round_trip_ms": heartbeat.clock_round_trip_ms,
                "synced_at": heartbeat.clock_synced_at,
                "calibration_revision": calibration.revision,
                "calibration_updated_at": calibration.updated_at,
                "calibration": {
                    "image_width": calibration.image_width,
                    "image_height": calibration.image_height,
                    "intrinsics": calibration.intrinsics,
                    "camera_to_world": calibration.camera_to_world,
                    "distortion_model": calibration.distortion_model,
                    "distortion_coefficients": calibration.distortion_coefficients,
                } if calibration.calibration_status == "geometry_validated_unverified" else None,
            }
        frames = [
            {"payload": record.payload, "created_at": record.created_at}
            for record in records
            if isinstance(record.payload, dict)
            and record.payload.get("schema") == "my-digital-life.pose-landmarks-2d.v1"
        ]
        try:
            bundle = select_synchronized_pose_landmark_bundle(
                frames, camera_states, landmark_id=landmark_id, now=now,
                max_time_skew_ms=max_time_skew_ms,
            )
        except CameraGeometryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        response = {
            "schema": "my-digital-life.camera-pose-landmark-bundle.v1",
            "entity_id": entity_id, "simulation_id": simulation_id,
            **bundle,
            "physical_calibration_verified": False,
            "world_state_updated": False,
        }
        if bundle.get("status") != "ready":
            return response
        try:
            estimate = triangulate_camera_observations(
                [
                    {key: item[key] for key in ("source_id", "observed_pixel", "calibration")}
                    for item in bundle["observations"]
                ],
            )
        except CameraGeometryError as exc:
            response.update({
                "status": "not_ready",
                "reason": "triangulation_quality_gate_rejected",
                "triangulation_error": str(exc),
            })
            return response
        response.update({
            "status": "estimated_unverified",
            "triangulation_performed": True,
            "triangulated_point": estimate["position_m"],
            "mean_reprojection_error_px": estimate["mean_reprojection_error_px"],
            "max_reprojection_error_px": estimate["max_reprojection_error_px"],
            "max_parallax_angle_deg": estimate["max_parallax_angle_deg"],
            "per_camera": estimate["per_camera"],
        })
        return response




@app.get("/api/v1/life/{entity_id}/simulations/{simulation_id}/cameras/pose-skeleton/latest")
def triangulate_latest_camera_pose_skeleton(
    entity_id: str, simulation_id: str,
    min_landmarks: int = Query(default=4, ge=1, le=13),
    max_time_skew_ms: float = Query(default=20.0, gt=0, le=100),
):
    """从同一采集时间槽的多路相机观察中生成部分三维人体关键点骨架。"""
    landmark_ids = [
        "nose", "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
        "left_wrist", "right_wrist", "left_hip", "right_hip", "left_knee",
        "right_knee", "left_ankle", "right_ankle",
    ]
    with SessionLocal() as db:
        _get_life(db, entity_id)
        session = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        if session.status != "running":
            raise HTTPException(status_code=409, detail="A running simulation is required for camera triangulation")
        now = utc_now()
        records = db.scalars(
            select(WorldObservationRecord).where(
                WorldObservationRecord.simulation_id == simulation_id,
                WorldObservationRecord.entity_id == entity_id,
                WorldObservationRecord.observation_type == "visual",
            ).order_by(WorldObservationRecord.created_at.desc()).limit(1000)
        ).all()
        pose_records = [
            record for record in records
            if isinstance(record.payload, dict)
            and record.payload.get("schema") == "my-digital-life.pose-landmarks-2d.v1"
        ]
        sources = {record.payload["source_id"].strip() for record in pose_records
                   if isinstance(record.payload.get("source_id"), str) and record.payload["source_id"].strip()}
        heartbeats = {
            item.source_id: item
            for item in db.scalars(select(CameraSourceHeartbeatRecord).where(
                CameraSourceHeartbeatRecord.simulation_id == simulation_id,
                CameraSourceHeartbeatRecord.entity_id == entity_id,
                CameraSourceHeartbeatRecord.source_id.in_(sources or {"__no_camera_sources__"}),
            )).all()
        }
        calibrations = {
            item.source_id: item
            for item in db.scalars(select(CameraCalibrationRecord).where(
                CameraCalibrationRecord.simulation_id == simulation_id,
                CameraCalibrationRecord.entity_id == entity_id,
                CameraCalibrationRecord.source_id.in_(sources or {"__no_camera_sources__"}),
            )).all()
        }
        camera_states = {}
        for source_id in sources:
            heartbeat, calibration = heartbeats.get(source_id), calibrations.get(source_id)
            if heartbeat is None or calibration is None:
                continue
            camera_states[source_id] = {
                "is_online": _camera_heartbeat_snapshot(heartbeat, now=now)["is_online"],
                "clock_sync_id": heartbeat.last_sync_id,
                "offset_ms": heartbeat.clock_offset_ms,
                "round_trip_ms": heartbeat.clock_round_trip_ms,
                "synced_at": heartbeat.clock_synced_at,
                "calibration_revision": calibration.revision,
                "calibration_updated_at": calibration.updated_at,
                "calibration": {
                    "image_width": calibration.image_width,
                    "image_height": calibration.image_height,
                    "intrinsics": calibration.intrinsics,
                    "camera_to_world": calibration.camera_to_world,
                    "distortion_model": calibration.distortion_model,
                    "distortion_coefficients": calibration.distortion_coefficients,
                } if calibration.calibration_status == "geometry_validated_unverified" else None,
            }
        frames = [{"payload": record.payload, "created_at": record.created_at} for record in pose_records]
        try:
            result = triangulate_synchronized_pose_skeleton(
                frames, camera_states, landmark_ids=landmark_ids, now=now,
                min_landmarks=min_landmarks, max_time_skew_ms=max_time_skew_ms,
            )
        except CameraGeometryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "schema": "my-digital-life.camera-pose-skeleton.v1",
            "entity_id": entity_id, "simulation_id": simulation_id,
            **result,
        }


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/events")
def create_simulation_event(
    entity_id: str,
    simulation_id: str,
    payload: SimulationEventCreateRequest,
):
    """验证持久化观察来源后应用一次模拟反馈，并返回幂等事件结果。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        try:
            return record_simulation_event(
                db,
                entity_id=entity_id,
                simulation_id=simulation_id,
                external_event_id=payload.external_event_id,
                event_type=payload.event_type,
                observation_ids=payload.observation_ids,
                payload=payload.payload,
            )
        except SimulationWorldError as exc:
            status_code = 409 if "running simulation" in str(exc) or "transition" in str(exc) else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/objects/{object_id}/mhr-rig")
def register_life_mhr_rig(
    entity_id: str, simulation_id: str, object_id: str, payload: MhrRigRegisterRequest,
):
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        _require_mhr_life_write_owner(life)
        try:
            return register_mhr_body_rig(
                db, entity_id=entity_id, simulation_id=simulation_id,
                object_id=object_id, skeleton=payload.skeleton,
                joint_limits=payload.joint_limits,
            )
        except BodyKinematicsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc




@app.post(
    "/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/mapping-credential"
)
def bind_life_mhr_rig_mapping_credential(
    entity_id: str, simulation_id: str, rig_id: str,
    payload: MhrRigReviewCredentialBindRequest,
):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=401, detail="绑定 MHR 审核凭证必须使用生命所有者用户会话")
    try:
        keyring = MhrReviewCredentialKeyring.from_json(
            os.getenv("MHR_REVIEW_CREDENTIAL_HMAC_KEYRING_JSON", "")
        )
    except MhrReviewCredentialError as exc:
        raise HTTPException(status_code=503, detail="MHR 审核凭证验签密钥环未配置或无效") from exc
    asset_root = os.getenv("MHR_TRUSTED_ASSET_ROOT", "")
    if not asset_root:
        raise HTTPException(status_code=503, detail="MHR 可信资产存储根目录未配置")
    try:
        store = MhrTrustedAssetStore(asset_root)
    except (OSError, MhrTrustedAssetError) as exc:
        raise HTTPException(status_code=503, detail="MHR 可信资产存储不可用") from exc
    with SessionLocal() as db:
        try:
            life = _get_life(db, entity_id, lock=True)
            _require_mhr_life_write_owner(life)
            rig = bind_mhr_rig_review_credential(
                db, entity_id=entity_id, simulation_id=simulation_id,
                rig_id=rig_id, credential_id=payload.credential_id,
                keyring=keyring, asset_store=store,
            )
            db.commit()
            return {
                "rig_id": rig.rig_id,
                "entity_id": rig.entity_id,
                "simulation_id": rig.simulation_id,
                "mapping_review_id": rig.mapping_review_id,
                "mapping_credential_id": rig.mapping_credential_id,
                "target_rig_asset_id": rig.target_rig_asset_id,
                "target_rig_asset_sha256": rig.target_rig_asset_sha256,
                "mapping_document_sha256": rig.mapping_document_sha256,
                "rig_definition_sha256": rig.rig_definition_sha256,
                "execution_authorized": False,
                "execution_scope": "credential_binding_only",
            }
        except MhrExecutionAuthorizationError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except HTTPException:
            db.rollback()
            raise
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Rig 审核凭证绑定发生并发或完整性冲突") from exc


@app.post("/api/v1/mhr-runtime/{runtime_id}/frames")
async def ingest_mhr_runtime_frame(runtime_id: str, request: Request):
    """Runtime HMAC 专用姿态帧入口；只允许已登记主体写入绑定的沙盒 Rig。"""
    if request.url.query:
        raise HTTPException(status_code=400, detail="Runtime frame requests must not contain query parameters")
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="Runtime frame requests must use application/json")
    body = await request.body()
    if not body or len(body) > 320 * 1024:
        raise HTTPException(status_code=413, detail="Runtime frame body is empty or exceeds 320 KiB")

    header_values = {
        "runtime_id": request.headers.get("x-mhr-runtime-id", ""),
        "key_id": request.headers.get("x-mhr-key-id", ""),
        "timestamp": request.headers.get("x-mhr-timestamp", ""),
        "nonce": request.headers.get("x-mhr-nonce", ""),
        "signature": request.headers.get("x-mhr-signature", ""),
    }
    if (
        header_values["runtime_id"] != runtime_id
        or not header_values["key_id"]
        or not header_values["timestamp"]
        or not header_values["nonce"]
        or not header_values["signature"]
    ):
        raise HTTPException(status_code=401, detail="Runtime authentication headers are missing or inconsistent")

    try:
        keyring = parse_keyring_json(os.getenv("MHR_RUNTIME_HMAC_KEYRING_JSON", ""))
    except MhrRuntimeAuthConfigError as exc:
        raise HTTPException(status_code=503, detail="Runtime authentication keyring is not configured correctly") from exc
    runtime_key = keyring.get((runtime_id, header_values["key_id"]))
    if runtime_key is None:
        raise HTTPException(status_code=401, detail="Runtime credential is not recognized")

    body_sha256 = hashlib.sha256(body).hexdigest()
    try:
        signature_valid = verify_request_signature(
            secret=runtime_key.secret,
            signature=header_values["signature"],
            method="POST",
            canonical_path=request.url.path,
            body_sha256=body_sha256,
            timestamp=header_values["timestamp"],
            nonce=header_values["nonce"],
            runtime_id=runtime_id,
            key_id=header_values["key_id"],
        )
    except MhrRuntimeRequestAuthError as exc:
        raise HTTPException(status_code=401, detail="Runtime request authentication failed") from exc
    if not signature_valid:
        raise HTTPException(status_code=401, detail="Runtime request signature is invalid")

    try:
        payload = MhrRigFrameRequest.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="Runtime MHR frame payload is invalid") from exc

    with SessionLocal() as db:
        try:
            principal, _key_record = resolve_active_runtime_credential(
                db,
                runtime_id=runtime_id,
                key_id=header_values["key_id"],
                secret=runtime_key.secret,
                required_scope="pose_frame:write",
            )
            life = db.scalar(
                select(LifeRecord)
                .where(LifeRecord.entity_id == principal.entity_id)
                .with_for_update()
            )
            simulation = db.scalar(
                select(SimulationSessionRecord)
                .where(
                    SimulationSessionRecord.simulation_id == principal.simulation_id,
                    SimulationSessionRecord.entity_id == principal.entity_id,
                )
                .with_for_update()
            )
            rig = db.scalar(
                select(BodyRigRecord)
                .where(
                    BodyRigRecord.rig_id == principal.rig_id,
                    BodyRigRecord.simulation_id == principal.simulation_id,
                    BodyRigRecord.entity_id == principal.entity_id,
                )
                .with_for_update()
            )
            if life is None or simulation is None or rig is None or rig.rig_format != "mhr_global_converted_v1":
                raise HTTPException(status_code=404, detail="Runtime principal asset binding is no longer valid")
            if simulation.status != "running":
                raise HTTPException(status_code=409, detail="Runtime frame ingestion requires a running simulation")
            active_body_action = db.scalar(
                select(BodyActionPlanRecord.plan_id)
                .where(
                    BodyActionPlanRecord.entity_id == principal.entity_id,
                    BodyActionPlanRecord.rig_id == principal.rig_id,
                    BodyActionPlanRecord.status.in_(["running", "paused"]),
                )
                .limit(1)
            )
            if active_body_action is not None:
                raise HTTPException(status_code=409, detail="Runtime frame ingestion is locked while a server-side body action checkpoint is active")

            purge_expired_runtime_nonces(
                db, now=datetime.now(timezone.utc), batch_size=100
            )
            consume_runtime_nonce(
                db,
                runtime_id=runtime_id,
                key_id=header_values["key_id"],
                nonce=header_values["nonce"],
                request_sha256=body_sha256,
                now=datetime.now(timezone.utc),
                retention_seconds=600,
            )
            result = apply_mhr_skeleton_pose(
                db,
                entity_id=principal.entity_id,
                simulation_id=principal.simulation_id,
                rig_id=principal.rig_id,
                skeleton=payload.skeleton,
                expected_revision=payload.expected_revision,
                commit=False,
            )
            db.commit()
            result["runtime_ingestion"] = True
            result["execution_scope"] = "sandbox_pose_input_only"
            result["external_actuators_connected"] = False
            return result
        except MhrRuntimePrincipalError as exc:
            db.rollback()
            message = str(exc).lower()
            status_code = 409 if "nonce" in message else (403 if "scope" in message or "权限" in message or "操作范围" in message else 401)
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
        except BodyKinematicsError as exc:
            db.rollback()
            status_code = 409 if str(exc).startswith("MHR frame revision conflict") else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Runtime frame transaction conflict") from exc
        except HTTPException:
            db.rollback()
            raise


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/frames")
def ingest_life_mhr_rig_frame(
    entity_id: str, simulation_id: str, rig_id: str, payload: MhrRigFrameRequest,
):
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        _require_mhr_life_write_owner(life)
        simulation = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ).with_for_update())
        if simulation is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        active_body_action = db.scalar(select(BodyActionPlanRecord.plan_id).where(
            BodyActionPlanRecord.entity_id == entity_id,
            BodyActionPlanRecord.rig_id == rig_id,
            BodyActionPlanRecord.status.in_(["running", "paused"]),
        ).limit(1))
        if active_body_action is not None:
            raise HTTPException(
                status_code=409,
                detail="MHR frame ingestion is locked while a server-side body action checkpoint is active",
            )
        try:
            return apply_mhr_skeleton_pose(
                db, entity_id=entity_id, simulation_id=simulation_id,
                rig_id=rig_id, skeleton=payload.skeleton,
                expected_revision=payload.expected_revision,
            )
        except BodyKinematicsError as exc:
            status_code = 409 if str(exc).startswith("MHR frame revision conflict") else 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc



@app.get("/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/pose")
def read_life_mhr_rig_pose(entity_id: str, simulation_id: str, rig_id: str):
    """读取指定 MHR 身体骨架的最新持久化姿态，供浏览器回放和核验。"""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        simulation = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ))
        if simulation is None:
            raise HTTPException(status_code=404, detail="Simulation not found for this life")
        rig = db.scalar(select(BodyRigRecord).where(
            BodyRigRecord.rig_id == rig_id,
            BodyRigRecord.simulation_id == simulation_id,
            BodyRigRecord.entity_id == entity_id,
        ))
        if rig is None:
            raise HTTPException(status_code=404, detail="Body rig not found for this life and simulation")
        pose = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.rig_id == rig_id,
            BodyPoseRecord.simulation_id == simulation_id,
            BodyPoseRecord.entity_id == entity_id,
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))
        if pose is None:
            raise HTTPException(status_code=404, detail="No persisted body pose exists for this rig")
        return {
            "schema": "digital-life.body-rig-pose.v1",
            "entity_id": entity_id,
            "simulation_id": simulation_id,
            "rig": {
                "rig_id": rig.rig_id,
                "rig_format": rig.rig_format,
                "joint_count": rig.joint_count,
                "hierarchy": rig.hierarchy,
                "rest_pose": rig.rest_pose,
                "joint_limits": rig.joint_limits,
            },
            "pose": {
                "pose_id": pose.pose_id,
                "revision": pose.revision,
                "requested_rotations": pose.requested_rotations,
                "root_position_m": pose.root_position_m,
                "local_transforms": pose.applied_local_transforms,
                "global_transforms": pose.global_transforms,
                "limit_hits": pose.limit_hits,
                "created_at": pose.created_at,
            },
            "execution_scope": "sandbox_only",
            "external_actuators_connected": False,
        }



def _body_action_safety_report(db, *, plan, life, simulation, pose, rig_id):
    balance = db.scalar(select(BodyBalanceFrameRecord).where(
        BodyBalanceFrameRecord.entity_id == life.entity_id,
        BodyBalanceFrameRecord.simulation_id == simulation.simulation_id,
        BodyBalanceFrameRecord.rig_id == rig_id,
        BodyBalanceFrameRecord.pose_revision == pose.revision,
    ).order_by(BodyBalanceFrameRecord.revision.desc()).limit(1))
    profiles = db.scalars(select(MuscleProfileRecord).where(
        MuscleProfileRecord.entity_id == life.entity_id,
        MuscleProfileRecord.rig_id == rig_id,
    ).order_by(MuscleProfileRecord.name).limit(256)).all()
    body_state_freshness = build_body_state_freshness_report(
        {
            "balance": {
                "observed_at": balance.created_at if balance is not None else None,
                "revision": balance.revision if balance is not None else None,
                "source": "persisted_body_balance_frame",
            },
            "skeleton_pose": {
                "observed_at": pose.created_at,
                "revision": pose.revision,
                "source": "persisted_body_pose",
            },
        },
        ttl_overrides={"balance": 30.0, "skeleton_pose": 30.0},
    )
    report = evaluate_body_action_safety(
        plan,
        life_status=life.status,
        autonomy_enabled=life.autonomy_enabled,
        simulation_status=simulation.status,
        current_pose_revision=pose.revision,
        balance_frame=({
            "pose_revision": balance.pose_revision,
            "stable": balance.stable,
            "stability_margin_m": balance.stability_margin_m,
            "support_contacts": balance.support_contacts,
        } if balance is not None else None),
        muscle_force_limits_n={item.name: item.max_isometric_force_n for item in profiles},
        muscle_parameter_provenance={
            item.name: {
                "source_type": item.parameter_source_type,
                "calibration_status": item.calibration_status,
            }
            for item in profiles
        },
        body_state_freshness=body_state_freshness,
    )
    return report


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/action-plans")
def create_body_action_plan(
    entity_id: str, simulation_id: str, rig_id: str, payload: BodyActionPlanCreate,
):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may create body action plans")
        simulation = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ).with_for_update())
        if simulation is None or simulation.status != "running":
            raise HTTPException(status_code=409, detail="A running simulation owned by this life is required")
        rig = db.scalar(select(BodyRigRecord).where(
            BodyRigRecord.rig_id == rig_id,
            BodyRigRecord.simulation_id == simulation_id,
            BodyRigRecord.entity_id == entity_id,
        ))
        if rig is None:
            raise HTTPException(status_code=404, detail="Body rig not found")
        pose = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.rig_id == rig_id,
            BodyPoseRecord.simulation_id == simulation_id,
            BodyPoseRecord.entity_id == entity_id,
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))
        if pose is None:
            raise HTTPException(status_code=409, detail="A persisted body pose is required")
        if pose.revision != payload.expected_pose_revision:
            raise HTTPException(status_code=409, detail="Body pose revision changed; refresh perception before planning")
        linked_goal = None
        if payload.goal_id is not None:
            linked_goal = db.scalar(select(GoalRecord).where(
                GoalRecord.goal_id == payload.goal_id,
                GoalRecord.entity_id == entity_id,
            ).with_for_update())
            if linked_goal is None:
                raise HTTPException(status_code=404, detail="Goal not found for this life")
            if linked_goal.status != "active" or linked_goal.progress >= 1.0:
                raise HTTPException(status_code=409, detail="Only an active, incomplete goal can be linked to a body action")
        elif payload.goal_progress_delta is not None:
            raise HTTPException(status_code=422, detail="goal_id is required when goal_progress_delta is supplied")
        profiles = db.scalars(select(MuscleProfileRecord).where(
            MuscleProfileRecord.rig_id == rig_id,
            MuscleProfileRecord.entity_id == entity_id,
        ).order_by(MuscleProfileRecord.name).limit(256)).all()
        try:
            plan = build_body_action_plan(
                entity_id=entity_id, simulation_id=simulation_id, rig_id=rig_id,
                muscle_profiles=[{"name": item.name} for item in profiles],
                excitations=payload.excitations,
                expected_pose_revision=payload.expected_pose_revision,
                delta_seconds=payload.delta_seconds, steps=payload.steps,
                source=payload.source,
                goal_id=linked_goal.goal_id if linked_goal is not None else None,
                expected_goal_progress=float(linked_goal.progress) if linked_goal is not None else None,
                goal_progress_delta=payload.goal_progress_delta,
            )
        except BodyActionPlanError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        duplicate = db.scalar(select(BodyActionPlanRecord.plan_id).where(
            BodyActionPlanRecord.entity_id == entity_id,
            BodyActionPlanRecord.plan_sha256 == plan["plan_sha256"],
        ))
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="An identical body action plan already exists")
        safety_report = _body_action_safety_report(
            db, plan=plan, life=life, simulation=simulation, pose=pose, rig_id=rig_id,
        )
        record = BodyActionPlanRecord(
            plan_id=str(uuid4()), entity_id=entity_id, simulation_id=simulation_id,
            rig_id=rig_id, goal_id=linked_goal.goal_id if linked_goal is not None else None,
            source_pose_revision=pose.revision,
            plan_sha256=plan["plan_sha256"], plan=plan,
            status="pending" if safety_report["decision"] == "cleared_for_owner_review" else "blocked",
            safety_review=safety_report,
            created_by=owner_id, created_at=utc_now(),
        )
        db.add(record)
        db.commit()
        return {
            "plan_id": record.plan_id, "entity_id": entity_id,
            "simulation_id": simulation_id, "rig_id": rig_id,
            "source_pose_revision": record.source_pose_revision,
            "plan_sha256": record.plan_sha256, "status": record.status,
            "plan": record.plan, "safety_review": record.safety_review, "execution_started": False,
        }


@app.post("/api/v1/life/{entity_id}/body-action-plans/{plan_id}/replan")
def replan_failed_body_action(entity_id: str, plan_id: str, payload: BodyActionPlanReplanCreate):
    """从失败证据生成新的待审核计划；绝不自动批准或执行。"""
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may replan body actions")
        if life.status in {"PAUSED", "STOPPED"} or life.autonomy_enabled:
            raise HTTPException(status_code=409, detail="Life must be active and autonomy must remain disabled")

        parent = db.scalar(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.plan_id == plan_id,
            BodyActionPlanRecord.entity_id == entity_id,
        ).with_for_update())
        if parent is None:
            raise HTTPException(status_code=404, detail="Parent body action plan not found")
        if parent.status != "failed":
            raise HTTPException(status_code=409, detail="Only a failed body action plan can be replanned")
        execution_result = parent.execution_result if isinstance(parent.execution_result, dict) else {}
        checkpoint = execution_result.get("failure_checkpoint")
        candidate = execution_result.get("failure_experience_candidate")
        if not isinstance(checkpoint, dict) or not isinstance(candidate, dict):
            raise HTTPException(status_code=409, detail="A persisted failure checkpoint and experience candidate are required")

        checkpoint_hash = checkpoint.get("failure_checkpoint_hash")
        candidate_hash = candidate.get("candidate_hash")
        candidate_id = candidate.get("candidate_id")
        checkpoint_unsigned = {key: value for key, value in checkpoint.items() if key != "failure_checkpoint_hash"}
        candidate_unsigned = {
            key: value for key, value in candidate.items()
            if key not in {"candidate_hash", "candidate_id"}
        }
        try:
            checkpoint_canonical = json.dumps(
                checkpoint_unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            candidate_canonical = json.dumps(
                candidate_unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            actual_checkpoint_hash = hashlib.sha256(checkpoint_canonical.encode("utf-8")).hexdigest()
            actual_candidate_hash = hashlib.sha256(candidate_canonical.encode("utf-8")).hexdigest()
        except (TypeError, ValueError, OverflowError):
            raise HTTPException(status_code=409, detail="Failure evidence contains invalid or non-finite data")
        if checkpoint_hash != actual_checkpoint_hash or candidate_hash != actual_candidate_hash:
            raise HTTPException(status_code=409, detail="Failure evidence integrity check failed")
        if not isinstance(candidate_id, str) or not candidate_id:
            raise HTTPException(status_code=409, detail="A persisted failure experience candidate ID is required")
        candidate_record = db.scalar(select(BodyActionExperienceCandidateRecord).where(
            BodyActionExperienceCandidateRecord.candidate_id == candidate_id,
            BodyActionExperienceCandidateRecord.entity_id == entity_id,
            BodyActionExperienceCandidateRecord.plan_id == parent.plan_id,
        ).with_for_update())
        persisted_candidate = (
            candidate_record.candidate
            if candidate_record is not None and isinstance(candidate_record.candidate, dict)
            else {}
        )
        persisted_unsigned = {
            key: value for key, value in persisted_candidate.items()
            if key not in {"candidate_hash", "candidate_id"}
        }
        try:
            persisted_canonical = json.dumps(
                persisted_unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            persisted_hash = hashlib.sha256(persisted_canonical.encode("utf-8")).hexdigest()
        except (TypeError, ValueError):
            persisted_hash = None
        if (
            candidate_record is None
            or candidate_record.candidate_sha256 != candidate_hash
            or persisted_hash != candidate_hash
            or persisted_candidate.get("candidate_hash") != candidate_hash
            or persisted_candidate.get("candidate_id") != candidate_id
            or candidate_record.parent_plan_hash != parent.plan_sha256
            or candidate_record.failure_checkpoint_hash != checkpoint_hash
            or candidate_record.status != "approved"
            or candidate_record.reviewed_by != owner_id
        ):
            raise HTTPException(status_code=409, detail="Failure experience candidate must pass owner approval before replanning")
        if checkpoint.get("parent_plan_hash") != parent.plan_sha256 or candidate.get("parent_plan_hash") != parent.plan_sha256:
            raise HTTPException(status_code=409, detail="Failure evidence does not belong to this parent plan")
        if candidate.get("status") != "candidate_pending_review" or candidate.get("promoted_to_confirmed_experience") is not False:
            raise HTTPException(status_code=409, detail="Failure experience candidate is not eligible for review")

        simulation = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == parent.simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ).with_for_update())
        rig = db.scalar(select(BodyRigRecord).where(
            BodyRigRecord.rig_id == parent.rig_id,
            BodyRigRecord.simulation_id == parent.simulation_id,
            BodyRigRecord.entity_id == entity_id,
        ))
        pose = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.rig_id == parent.rig_id,
            BodyPoseRecord.simulation_id == parent.simulation_id,
            BodyPoseRecord.entity_id == entity_id,
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))
        if simulation is None or simulation.status != "running" or rig is None or pose is None:
            raise HTTPException(status_code=409, detail="Current simulation, rig and pose must be available")
        if payload.expected_pose_revision != pose.revision:
            raise HTTPException(status_code=409, detail="Replan pose revision is stale; refresh the current body pose")
        linked_goal = None
        if payload.goal_id is not None:
            linked_goal = db.scalar(select(GoalRecord).where(
                GoalRecord.goal_id == payload.goal_id,
                GoalRecord.entity_id == entity_id,
            ).with_for_update())
            if linked_goal is None:
                raise HTTPException(status_code=404, detail="Goal not found for this life")
            if linked_goal.status != "active" or linked_goal.progress >= 1.0:
                raise HTTPException(status_code=409, detail="Only an active, incomplete goal can be linked to a replanned action")
        elif payload.goal_progress_delta is not None:
            raise HTTPException(status_code=422, detail="goal_id is required when goal_progress_delta is supplied")

        profiles = db.scalars(select(MuscleProfileRecord).where(
            MuscleProfileRecord.rig_id == parent.rig_id,
            MuscleProfileRecord.entity_id == entity_id,
        ).order_by(MuscleProfileRecord.name).limit(256)).all()
        try:
            plan = build_body_action_plan(
                entity_id=entity_id, simulation_id=parent.simulation_id, rig_id=parent.rig_id,
                muscle_profiles=[{"name": item.name} for item in profiles],
                excitations=payload.excitations,
                expected_pose_revision=payload.expected_pose_revision,
                delta_seconds=payload.delta_seconds, steps=payload.steps,
                source=payload.source,
                goal_id=linked_goal.goal_id if linked_goal is not None else None,
                expected_goal_progress=float(linked_goal.progress) if linked_goal is not None else None,
                goal_progress_delta=payload.goal_progress_delta,
            )
        except BodyActionPlanError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        world_state = simulation.world_state if isinstance(simulation.world_state, dict) else {}
        current_world_revision = world_state.get("tick_index", 0)
        if isinstance(current_world_revision, bool) or not isinstance(current_world_revision, int) or current_world_revision < 0:
            current_world_revision = 0
        parent_total_steps = parent.plan.get("steps") if isinstance(parent.plan, dict) else None
        failed_step = checkpoint.get("failed_step")
        completed_steps = checkpoint.get("completed_steps")
        partial_checkpoints = checkpoint.get("partial_success_checkpoints", [])
        if (
            isinstance(parent_total_steps, bool) or not isinstance(parent_total_steps, int)
            or parent_total_steps < 1
            or isinstance(failed_step, bool) or not isinstance(failed_step, int)
            or not 1 <= failed_step <= parent_total_steps
            or not isinstance(completed_steps, list)
            or completed_steps != list(range(1, failed_step))
            or not isinstance(partial_checkpoints, list)
        ):
            raise HTTPException(status_code=409, detail="Failure checkpoint step lineage is inconsistent")
        remaining_steps = parent_total_steps - len(completed_steps)
        if payload.steps > remaining_steps:
            raise HTTPException(status_code=422, detail="Replanned steps cannot exceed the remaining parent-plan steps")
        plan["replan_lineage"] = {
            "schema": "digital-life.body-action-replan-lineage.v1",
            "parent_plan_id": parent.plan_id,
            "parent_plan_hash": parent.plan_sha256,
            "replan_reason": payload.replan_reason.strip(),
            "failure_checkpoint_hash": checkpoint_hash,
            "failure_experience_candidate_id": candidate_id,
            "failure_experience_candidate_hash": candidate_hash,
            "failed_step": failed_step,
            "completed_steps": completed_steps,
            "partial_success_checkpoints": partial_checkpoints,
            "resume_from_step": failed_step,
            "skip_completed_steps": True,
            "original_total_steps": parent_total_steps,
            "remaining_steps_at_failure": remaining_steps,
            "previous_world_revision": checkpoint.get("world_revision"),
            "current_world_revision": current_world_revision,
            "previous_pose_revision": checkpoint.get("pose_revision"),
            "current_pose_revision": pose.revision,
            "reapproval_required": True,
            "approval_status": "pending_owner_approval",
            "automatic_execution": False,
        }
        unsigned_plan = {key: value for key, value in plan.items() if key != "plan_sha256"}
        canonical_plan = json.dumps(unsigned_plan, sort_keys=True, separators=(",", ":"), allow_nan=False)
        plan["plan_sha256"] = hashlib.sha256(canonical_plan.encode("utf-8")).hexdigest()

        duplicate = db.scalar(select(BodyActionPlanRecord.plan_id).where(
            BodyActionPlanRecord.entity_id == entity_id,
            BodyActionPlanRecord.plan_sha256 == plan["plan_sha256"],
        ))
        if duplicate is not None:
            raise HTTPException(status_code=409, detail="An identical body action plan already exists")
        safety_report = _body_action_safety_report(
            db, plan=plan, life=life, simulation=simulation, pose=pose, rig_id=parent.rig_id,
        )
        record = BodyActionPlanRecord(
            plan_id=str(uuid4()), entity_id=entity_id,
            simulation_id=parent.simulation_id, rig_id=parent.rig_id,
            goal_id=linked_goal.goal_id if linked_goal is not None else None,
            source_pose_revision=pose.revision,
            plan_sha256=plan["plan_sha256"], plan=plan,
            status="pending" if safety_report["decision"] == "cleared_for_owner_review" else "blocked",
            safety_review=safety_report, created_by=owner_id, created_at=utc_now(),
            execution_result={
                "schema": "digital-life.body-action-replan-record.v1",
                "parent_plan_id": parent.plan_id,
                "parent_plan_hash": parent.plan_sha256,
                "failure_checkpoint_hash": checkpoint_hash,
                "failure_experience_candidate_id": candidate_id,
                "failure_experience_candidate_hash": candidate_hash,
                "replan_reason": payload.replan_reason.strip(),
                "approval_required": True,
                "execution_started": False,
            },
        )
        db.add(record)
        db.commit()
        return {
            "plan_id": record.plan_id, "parent_plan_id": parent.plan_id,
            "entity_id": entity_id, "simulation_id": parent.simulation_id,
            "rig_id": parent.rig_id, "source_pose_revision": record.source_pose_revision,
            "plan_sha256": record.plan_sha256, "status": record.status,
            "plan": record.plan, "safety_review": record.safety_review,
            "failure_checkpoint_hash": checkpoint_hash,
            "failure_experience_candidate_id": candidate_id,
            "failure_experience_candidate_hash": candidate_hash,
            "approval_required": True, "execution_started": False,
        }


@app.get("/api/v1/life/{entity_id}/body-action-experience-candidates")
def list_body_action_experience_candidates(
    entity_id: str,
    status: str | None = Query(default=None, pattern="^(pending_review|approved|rejected|archived)$"),
    limit: int = Query(default=20, ge=1, le=100),
):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may inspect experience candidates")
        query = select(BodyActionExperienceCandidateRecord).where(
            BodyActionExperienceCandidateRecord.entity_id == entity_id,
        )
        if status is not None:
            query = query.where(BodyActionExperienceCandidateRecord.status == status)
        records = db.scalars(
            query.order_by(BodyActionExperienceCandidateRecord.created_at.desc()).limit(limit)
        ).all()
        return [{
            "candidate_id": item.candidate_id,
            "plan_id": item.plan_id,
            "simulation_id": item.simulation_id,
            "parent_plan_hash": item.parent_plan_hash,
            "failure_checkpoint_hash": item.failure_checkpoint_hash,
            "candidate_sha256": item.candidate_sha256,
            "failed_step": item.failed_step,
            "candidate": item.candidate,
            "status": item.status,
            "reviewed_by": item.reviewed_by,
            "review_note": item.review_note,
            "reviewed_at": item.reviewed_at,
            "promoted_to_confirmed_experience": False,
            "promoted_memory_id": item.promoted_memory_id,
            "created_at": item.created_at,
        } for item in records]


@app.post("/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/review")
def review_body_action_experience_candidate(
    entity_id: str, candidate_id: str, payload: BodyActionExperienceReview,
):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may review experience candidates")
        record = db.scalar(select(BodyActionExperienceCandidateRecord).where(
            BodyActionExperienceCandidateRecord.candidate_id == candidate_id,
            BodyActionExperienceCandidateRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Body action experience candidate not found")
        if record.status != "pending_review":
            raise HTTPException(status_code=409, detail="Only a pending experience candidate can be reviewed")
        candidate_document = record.candidate if isinstance(record.candidate, dict) else {}
        candidate_unsigned = {
            key: value for key, value in candidate_document.items()
            if key not in {"candidate_hash", "candidate_id"}
        }
        try:
            candidate_canonical = json.dumps(
                candidate_unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            candidate_hash = hashlib.sha256(candidate_canonical.encode("utf-8")).hexdigest()
        except (TypeError, ValueError):
            candidate_hash = None
        if (
            candidate_hash != record.candidate_sha256
            or candidate_document.get("candidate_hash") != record.candidate_sha256
            or candidate_document.get("candidate_id") != record.candidate_id
        ):
            raise HTTPException(status_code=409, detail="Experience candidate integrity check failed")
        record.status = payload.decision
        record.reviewed_by = owner_id
        record.review_note = payload.note.strip() or None
        record.reviewed_at = utc_now()
        db.commit()
        return {
            "candidate_id": record.candidate_id,
            "plan_id": record.plan_id,
            "candidate_sha256": record.candidate_sha256,
            "status": record.status,
            "reviewed_by": record.reviewed_by,
            "review_note": record.review_note,
            "reviewed_at": record.reviewed_at,
            "promoted_to_confirmed_experience": False,
            "memory_promotion": "not_performed",
        }


@app.post("/api/v1/life/{entity_id}/body-action-experience-candidates/{candidate_id}/promote")
def promote_body_action_experience_candidate_to_memory(entity_id: str, candidate_id: str):
    """将已审核通过的失败事件显式写入短期情景记忆；不推断通用动作规则。"""
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may promote experience candidates")
        record = db.scalar(select(BodyActionExperienceCandidateRecord).where(
            BodyActionExperienceCandidateRecord.candidate_id == candidate_id,
            BodyActionExperienceCandidateRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Body action experience candidate not found")
        if record.status != "approved" or record.reviewed_by != owner_id:
            raise HTTPException(status_code=409, detail="An owner-approved experience candidate is required")

        if record.promoted_memory_id is not None:
            existing_memory = db.get(MemoryRecord, record.promoted_memory_id)
            if existing_memory is None:
                raise HTTPException(status_code=409, detail="The linked memory record is unavailable; promotion cannot be repeated")
            return {
                "candidate_id": record.candidate_id,
                "candidate_status": record.status,
                "memory": MemoryState.model_validate(existing_memory).model_dump(mode="json"),
                "memory_promotion": "already_promoted",
                "created": False,
                "persistent_memory_created": False,
                "external_actuators_connected": False,
            }

        candidate = record.candidate if isinstance(record.candidate, dict) else {}
        unsigned_candidate = {
            key: value for key, value in candidate.items()
            if key not in {"candidate_hash", "candidate_id"}
        }
        checkpoint = None
        parent = db.scalar(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.plan_id == record.plan_id,
            BodyActionPlanRecord.entity_id == entity_id,
        ).with_for_update())
        execution_result = parent.execution_result if parent is not None and isinstance(parent.execution_result, dict) else {}
        checkpoint = execution_result.get("failure_checkpoint")
        persisted_candidate = execution_result.get("failure_experience_candidate")
        try:
            candidate_canonical = json.dumps(
                unsigned_candidate, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            candidate_hash = hashlib.sha256(candidate_canonical.encode("utf-8")).hexdigest()
            unsigned_checkpoint = {
                key: value for key, value in checkpoint.items()
                if key != "failure_checkpoint_hash"
            } if isinstance(checkpoint, dict) else None
            checkpoint_canonical = json.dumps(
                unsigned_checkpoint, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            checkpoint_hash = hashlib.sha256(checkpoint_canonical.encode("utf-8")).hexdigest()
        except (TypeError, ValueError, OverflowError):
            raise HTTPException(status_code=409, detail="Experience candidate evidence is malformed")
        if (
            candidate_hash != record.candidate_sha256
            or candidate.get("candidate_hash") != record.candidate_sha256
            or candidate.get("candidate_id") != record.candidate_id
            or candidate.get("failure_checkpoint_hash") != record.failure_checkpoint_hash
            or checkpoint_hash != record.failure_checkpoint_hash
            or not isinstance(persisted_candidate, dict)
            or persisted_candidate.get("candidate_id") != record.candidate_id
            or persisted_candidate.get("candidate_hash") != record.candidate_sha256
            or parent is None
            or parent.status != "failed"
            or parent.plan_sha256 != record.parent_plan_hash
            or checkpoint.get("parent_plan_hash") != record.parent_plan_hash
            or candidate.get("parent_plan_hash") != record.parent_plan_hash
        ):
            raise HTTPException(status_code=409, detail="Experience candidate provenance or integrity check failed")

        failed_step = candidate.get("failed_step")
        failure_reason = candidate.get("failure_reason")
        if (
            isinstance(failed_step, bool) or not isinstance(failed_step, int) or failed_step < 1
            or not isinstance(failure_reason, str) or not failure_reason.strip()
        ):
            raise HTTPException(status_code=409, detail="Experience candidate does not contain a valid failure event")
        now = utc_now()
        occurred_at = record.created_at
        if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
            occurred_at = occurred_at.replace(tzinfo=timezone.utc)
        memory_id = str(uuid4())
        memory = MemoryRecord(
            memory_id=memory_id,
            entity_id=entity_id,
            memory_type="episodic",
            memory_tier="short_term",
            content=(
                f"沙盒身体动作失败事件：计划 {record.plan_id} 在第 {failed_step} 步停止。"
                f"记录的失败信息：{failure_reason[:2000]}"
            ),
            importance=0.65,
            confidence=0.65,
            source=f"body_action_candidate:{record.candidate_id}",
            occurred_at=occurred_at,
            expires_at=now + timedelta(days=30),
            context={
                "schema": "digital-life.body-action-failure-memory.v1",
                "candidate_id": record.candidate_id,
                "candidate_sha256": record.candidate_sha256,
                "parent_plan_id": record.plan_id,
                "parent_plan_sha256": record.parent_plan_hash,
                "failure_checkpoint_hash": record.failure_checkpoint_hash,
                "failed_step": failed_step,
                "completed_steps": candidate.get("completed_steps", []),
                "world_revision": candidate.get("world_revision"),
                "pose_revision": candidate.get("pose_revision"),
                "evidence_status": "owner_approved_server_recorded_simulation_failure",
                "sandbox_only": True,
                "external_actuators_connected": False,
                "general_rule_inferred": False,
                "owner_reviewed_by": owner_id,
                "owner_reviewed_at": record.reviewed_at.isoformat() if record.reviewed_at else None,
            },
            is_archived=False,
            recall_count=0,
        )
        db.add(memory)
        record.promoted_memory_id = memory_id
        db.commit()
        db.refresh(memory)
        return {
            "candidate_id": record.candidate_id,
            "candidate_status": record.status,
            "memory": MemoryState.model_validate(memory).model_dump(mode="json"),
            "memory_promotion": "created",
            "created": True,
            "persistent_memory_created": True,
            "external_actuators_connected": False,
        }


@app.get("/api/v1/life/{entity_id}/body-action-plans")
def list_body_action_plans(entity_id: str, limit: int = Query(default=20, ge=1, le=100)):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may inspect body action plans")
        records = db.scalars(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.entity_id == entity_id,
        ).order_by(BodyActionPlanRecord.created_at.desc()).limit(limit)).all()
        return [{
            "plan_id": item.plan_id, "simulation_id": item.simulation_id,
            "rig_id": item.rig_id, "goal_id": item.goal_id,
            "source_pose_revision": item.source_pose_revision,
            "plan_sha256": item.plan_sha256, "status": item.status,
            "plan": item.plan,
            "reviewed_by": item.reviewed_by, "review_note": item.review_note,
            "resulting_pose_revision": item.resulting_pose_revision,
            "execution_result": item.execution_result, "execution_step": item.execution_step,
            "steps_total": item.plan.get("steps") if isinstance(item.plan, dict) else None,
            "safety_review": item.safety_review, "created_at": item.created_at,
        } for item in records]


@app.get("/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/muscle-profiles")
def list_muscle_profiles(entity_id: str, simulation_id: str, rig_id: str):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may inspect muscle profiles")
        rig = db.scalar(select(BodyRigRecord).where(
            BodyRigRecord.rig_id == rig_id,
            BodyRigRecord.simulation_id == simulation_id,
            BodyRigRecord.entity_id == entity_id,
        ))
        if rig is None:
            raise HTTPException(status_code=404, detail="Body rig not found")
        profiles = db.scalars(select(MuscleProfileRecord).where(
            MuscleProfileRecord.entity_id == entity_id,
            MuscleProfileRecord.rig_id == rig_id,
        ).order_by(MuscleProfileRecord.name)).all()
        return [{
            "muscle_id": item.muscle_id,
            "name": item.name,
            "origin_joint": item.origin_joint,
            "insertion_joint": item.insertion_joint,
            "target_joint": item.target_joint,
            "max_isometric_force_n": item.max_isometric_force_n,
            "optimal_fiber_length_m": item.optimal_fiber_length_m,
            "tendon_slack_length_m": item.tendon_slack_length_m,
            "pennation_angle_rad": item.pennation_angle_rad,
            "moment_arm_m": item.moment_arm_m,
            "moment_arm_mode": item.moment_arm_mode,
            "torque_axis_xyz": item.torque_axis_xyz,
            "origin_offset_m": item.origin_offset_m,
            "insertion_offset_m": item.insertion_offset_m,
            "via_points": item.via_points,
            "joint_contributions": item.joint_contributions,
            "activation_tau_s": item.activation_tau_s,
            "parameter_provenance": {
                "source_type": item.parameter_source_type,
                "source_name": item.parameter_source_name,
                "source_version": item.parameter_source_version,
                "source_locator": item.parameter_source_locator,
                "source_license": item.parameter_source_license,
                "source_sha256": item.parameter_source_sha256,
                "calibration_status": item.calibration_status,
            },
            "actuator_eligibility": "sandbox_only_unverified_parameters",
            "created_at": item.created_at,
        } for item in profiles]


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/muscle-profiles")
def create_muscle_profile(
    entity_id: str, simulation_id: str, rig_id: str, payload: MuscleProfileCreate,
):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may configure muscle profiles")
        try:
            return configure_muscle_profile(
                db,
                entity_id=entity_id,
                simulation_id=simulation_id,
                rig_id=rig_id,
                **payload.model_dump(),
            )
        except MuscleDynamicsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/muscle-activation-steps")
def step_life_muscle_activation(
    entity_id: str, simulation_id: str, rig_id: str,
    payload: MuscleActivationStepRequest,
):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may step muscle activation")
        try:
            result = step_muscle_activation(
                db,
                entity_id=entity_id,
                simulation_id=simulation_id,
                rig_id=rig_id,
                excitations=payload.excitations,
                delta_seconds=payload.delta_seconds,
            )
            return {
                **result,
                "execution_scope": "sandbox_only",
                "actuator_status": "sandbox_proposal_only",
                "pose_modified": False,
                "external_actuators_connected": False,
            }
        except MuscleDynamicsError as exc:
            detail = str(exc)
            status_code = 409 if (
                "running simulation" in detail
                or "persisted body pose" in detail
                or "Body rig not found" in detail
            ) else 422
            raise HTTPException(status_code=status_code, detail=detail) from exc


@app.get("/api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/muscle-activation-frames")
def list_life_muscle_activation_frames(
    entity_id: str, simulation_id: str, rig_id: str,
    limit: int = Query(default=50, ge=1, le=200),
):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may inspect muscle activation frames")
        rig = db.scalar(select(BodyRigRecord).where(
            BodyRigRecord.rig_id == rig_id,
            BodyRigRecord.simulation_id == simulation_id,
            BodyRigRecord.entity_id == entity_id,
        ))
        if rig is None:
            raise HTTPException(status_code=404, detail="Body rig not found")
        records = db.scalars(select(MuscleActivationFrameRecord).where(
            MuscleActivationFrameRecord.entity_id == entity_id,
            MuscleActivationFrameRecord.simulation_id == simulation_id,
            MuscleActivationFrameRecord.rig_id == rig_id,
        ).order_by(
            MuscleActivationFrameRecord.created_at.desc(),
            MuscleActivationFrameRecord.revision.desc(),
        ).limit(limit)).all()
        return [{
            "frame_id": item.frame_id,
            "muscle_id": item.muscle_id,
            "revision": item.revision,
            "body_pose_revision": item.body_pose_revision,
            "excitation": item.excitation,
            "activation": item.activation,
            "musculotendon_length_m": item.musculotendon_length_m,
            "normalized_fiber_length": item.normalized_fiber_length,
            "fiber_velocity_m_s": item.fiber_velocity_m_s,
            "force_length_factor": item.force_length_factor,
            "force_velocity_factor": item.force_velocity_factor,
            "force_n": item.force_n,
            "torque_nm": item.torque_nm,
            "joint_torque_vectors_nm": item.joint_torque_vectors_nm,
            "created_at": item.created_at,
        } for item in records]


@app.get("/api/v1/life/{entity_id}/muscle-profiles/{muscle_id}/review-events")
def list_muscle_parameter_reviews(entity_id: str, muscle_id: str, limit: int = Query(default=50, ge=1, le=200)):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may inspect muscle parameter reviews")
        profile = db.scalar(select(MuscleProfileRecord).where(
            MuscleProfileRecord.muscle_id == muscle_id,
            MuscleProfileRecord.entity_id == entity_id,
        ))
        if profile is None:
            raise HTTPException(status_code=404, detail="Muscle profile not found")
        records = db.scalars(select(MuscleParameterReviewRecord).where(
            MuscleParameterReviewRecord.entity_id == entity_id,
            MuscleParameterReviewRecord.muscle_id == muscle_id,
        ).order_by(MuscleParameterReviewRecord.created_at.desc()).limit(limit)).all()
        return [{
            "review_id": item.review_id,
            "muscle_id": item.muscle_id,
            "reviewer_user_id": item.reviewer_user_id,
            "evidence_sha256": item.evidence_sha256,
            "decision": item.decision,
            "review_scope": item.review_scope,
            "note": item.note,
            "parameter_snapshot": item.parameter_snapshot,
            "created_at": item.created_at,
        } for item in records]


@app.post("/api/v1/life/{entity_id}/muscle-profiles/{muscle_id}/review-events")
def create_muscle_parameter_review(entity_id: str, muscle_id: str, payload: MuscleParameterReviewCreate):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may review muscle parameters")
        profile = db.scalar(select(MuscleProfileRecord).where(
            MuscleProfileRecord.muscle_id == muscle_id,
            MuscleProfileRecord.entity_id == entity_id,
        ).with_for_update())
        if profile is None:
            raise HTTPException(status_code=404, detail="Muscle profile not found")
        snapshot = muscle_parameter_evidence_snapshot(profile)
        evidence_sha256 = hashlib.sha256(
            json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if payload.evidence_sha256.lower() != evidence_sha256:
            raise HTTPException(status_code=409, detail="Muscle parameter evidence changed; refresh the snapshot before reviewing")
        existing = db.scalar(select(MuscleParameterReviewRecord).where(
            MuscleParameterReviewRecord.muscle_id == muscle_id,
            MuscleParameterReviewRecord.idempotency_key == payload.idempotency_key,
        ))
        if existing is not None:
            if (
                existing.evidence_sha256 != evidence_sha256
                or existing.decision != payload.decision
                or existing.note != payload.note
                or existing.reviewer_user_id != owner_id
            ):
                raise HTTPException(status_code=409, detail="Idempotency key was already used for a different review")
            return {
                "review_id": existing.review_id,
                "evidence_sha256": existing.evidence_sha256,
                "decision": existing.decision,
                "review_scope": existing.review_scope,
                "idempotent_replay": True,
                "calibration_status": profile.calibration_status,
                "real_world_clearance": False,
            }
        record = MuscleParameterReviewRecord(
            review_id=str(uuid4()),
            muscle_id=muscle_id,
            entity_id=entity_id,
            reviewer_user_id=owner_id,
            idempotency_key=payload.idempotency_key,
            evidence_sha256=evidence_sha256,
            parameter_snapshot=snapshot,
            decision=payload.decision,
            review_scope="owner_screening_only",
            note=payload.note,
        )
        db.add(record)
        db.commit()
        return {
            "review_id": record.review_id,
            "evidence_sha256": evidence_sha256,
            "decision": record.decision,
            "review_scope": record.review_scope,
            "idempotent_replay": False,
            "calibration_status": profile.calibration_status,
            "real_world_clearance": False,
        }


@app.post("/api/v1/life/{entity_id}/muscle-profiles/{muscle_id}/calibration-reviews", status_code=201)
def create_muscle_parameter_calibration_review(
    entity_id: str, muscle_id: str, payload: MuscleParameterCalibrationReviewCreate,
):
    reviewer_id = current_user_id.get()
    if reviewer_id is None:
        raise HTTPException(status_code=403, detail="独立校准审核必须使用审核员用户会话")
    with SessionLocal() as db:
        try:
            record = create_muscle_calibration_review(
                db, entity_id=entity_id, muscle_id=muscle_id, reviewer_user_id=reviewer_id,
                decision=payload.decision, evidence_sha256=payload.evidence_sha256,
                idempotency_key=payload.idempotency_key,
                reviewer_attestation=payload.reviewer_attestation, note=payload.note,
            )
            db.commit()
            db.refresh(record)
            return {
                "calibration_id": record.calibration_id, "muscle_id": record.muscle_id,
                "decision": record.decision, "status": record.status,
                "validation_level": record.validation_level, "review_scope": record.review_scope,
                "parameter_snapshot_sha256": record.parameter_snapshot_sha256,
                "evidence_sha256": record.evidence_sha256, "created_at": record.created_at,
                "real_world_clearance": False,
            }
        except MuscleCalibrationReviewError as exc:
            db.rollback()
            raise HTTPException(status_code=403 if "审核员" in str(exc) or "提交人" in str(exc) else 409, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="当前参数快照已存在有效的独立来源审阅记录") from exc


@app.post("/api/v1/life/{entity_id}/muscle-profiles/{muscle_id}/calibration-reviews/{calibration_id}/revoke")
def revoke_muscle_parameter_calibration_review(
    entity_id: str, muscle_id: str, calibration_id: str, payload: MuscleParameterCalibrationRevoke,
):
    reviewer_id = current_user_id.get()
    if reviewer_id is None:
        raise HTTPException(status_code=403, detail="撤销来源审阅必须使用审核员用户会话")
    with SessionLocal() as db:
        try:
            record = revoke_muscle_calibration_review(
                db, entity_id=entity_id, muscle_id=muscle_id, calibration_id=calibration_id,
                reviewer_user_id=reviewer_id, reason=payload.reason,
            )
            db.commit()
            return {
                "calibration_id": record.calibration_id, "status": record.status,
                "revoked_at": record.revoked_at, "revoked_by": record.revoked_by,
                "revocation_reason": record.revocation_reason, "real_world_clearance": False,
            }
        except MuscleCalibrationReviewError as exc:
            db.rollback()
            raise HTTPException(status_code=403 if "审核员" in str(exc) or "提交人" in str(exc) else 409, detail=str(exc)) from exc


@app.post("/api/v1/life/{entity_id}/body-action-plans/{plan_id}/review")
def review_body_action_plan(entity_id: str, plan_id: str, payload: BodyActionPlanReview):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may review body action plans")
        record = db.scalar(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.plan_id == plan_id,
            BodyActionPlanRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Body action plan not found")
        if record.status != "pending":
            raise HTTPException(status_code=409, detail="Only pending body action plans can be reviewed")
        if payload.approved_plan_sha256 != record.plan_sha256:
            raise HTTPException(status_code=409, detail="Review hash does not match the stored plan")
        simulation = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == record.simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ).with_for_update())
        pose = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.rig_id == record.rig_id,
            BodyPoseRecord.simulation_id == record.simulation_id,
            BodyPoseRecord.entity_id == entity_id,
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))
        if payload.decision == "approved":
            if simulation is None or pose is None:
                raise HTTPException(status_code=409, detail="Source simulation or pose is unavailable")
            try:
                verify_body_action_approval(
                    record.plan, approved_plan_sha256=payload.approved_plan_sha256,
                    current_pose_revision=pose.revision, simulation_status=simulation.status,
                    life_status=life.status,
                )
            except BodyActionPlanError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            safety_report = _body_action_safety_report(
                db, plan=record.plan, life=life, simulation=simulation,
                pose=pose, rig_id=record.rig_id,
            )
            record.safety_review = safety_report
            if safety_report["decision"] != "cleared_for_owner_review":
                record.status = "blocked"
                record.reviewed_by = owner_id
                record.review_note = "Blocked by deterministic safety gate: " + ", ".join(safety_report["reasons"])
                record.reviewed_at = utc_now()
                db.commit()
                raise HTTPException(status_code=409, detail={
                    "message": "Body action blocked by independent safety gate",
                    "safety_review": safety_report,
                })
        record.status = payload.decision
        record.reviewed_by = owner_id
        record.review_note = payload.note.strip()
        record.reviewed_at = utc_now()
        db.commit()
        return {
            "plan_id": record.plan_id, "status": record.status,
            "reviewed_by": record.reviewed_by, "reviewed_at": record.reviewed_at,
            "safety_review": record.safety_review, "execution_started": False, "side_effects_performed": False,
        }


def _advance_body_action_plan_step(db, *, record, life, simulation, pose):
    if record.execution_step >= record.plan["steps"]:
        raise BodyActionPlanError("All body action checkpoints have already been completed")
    expected_revision = record.resulting_pose_revision if record.execution_step else record.source_pose_revision
    if pose.revision != expected_revision:
        raise BodyActionPlanError(
            f"Body action checkpoint conflict: expected pose revision {expected_revision}, current {pose.revision}"
        )
    goal_progress_contract = record.plan.get("goal_progress")
    linked_goal = None
    if goal_progress_contract is not None:
        if not isinstance(goal_progress_contract, dict):
            raise BodyActionPlanError("Stored goal progress contract is malformed")
        linked_goal = db.scalar(select(GoalRecord).where(
            GoalRecord.goal_id == goal_progress_contract.get("goal_id"),
            GoalRecord.entity_id == record.entity_id,
        ).with_for_update())
        if linked_goal is None or linked_goal.status != "active":
            raise BodyActionPlanError("Linked goal is missing or is no longer active")
        expected_goal_progress = goal_progress_contract.get("expected_progress")
        if (
            isinstance(expected_goal_progress, bool)
            or not isinstance(expected_goal_progress, (int, float))
            or not math.isfinite(float(expected_goal_progress))
            or abs(float(linked_goal.progress) - float(expected_goal_progress)) > 1e-8
        ):
            raise BodyActionPlanError("Linked goal progress changed after this action plan was created")
    verify_body_action_approval(
        record.plan, approved_plan_sha256=record.plan_sha256,
        current_pose_revision=record.source_pose_revision,
        simulation_status=simulation.status, life_status=life.status,
    )
    step_plan = dict(record.plan)
    step_plan["expected_pose_revision"] = pose.revision
    safety_report = _body_action_safety_report(
        db, plan=step_plan, life=life, simulation=simulation,
        pose=pose, rig_id=record.rig_id,
    )
    record.safety_review = safety_report
    if safety_report["decision"] != "cleared_for_owner_review":
        raise BodyActionSafetyError(
            "Pre-step safety gate rejected action: " + ", ".join(safety_report["reasons"])
        )

    result = step_body_control(
        db, entity_id=record.entity_id, simulation_id=record.simulation_id,
        rig_id=record.rig_id, excitations=record.plan["excitations"],
        delta_seconds=record.plan["delta_seconds"],
        expected_pose_revision=pose.revision, commit=False,
    )
    next_revision = result["joint_state"]["body_pose_revision"]
    balance_result = evaluate_body_balance(
        db, entity_id=record.entity_id, simulation_id=record.simulation_id,
        rig_id=record.rig_id, commit=False,
    )
    # SessionLocal disables autoflush; the post-step safety query must see
    # the balance frame created in this same transaction.
    db.flush()
    next_pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.rig_id == record.rig_id,
        BodyPoseRecord.simulation_id == record.simulation_id,
        BodyPoseRecord.entity_id == record.entity_id,
        BodyPoseRecord.revision == next_revision,
    ))
    next_plan = dict(record.plan)
    next_plan["expected_pose_revision"] = next_revision
    if next_pose is None:
        raise BodyActionSafetyError("The post-step body pose was not persisted")
    next_report = _body_action_safety_report(
        db, plan=next_plan, life=life, simulation=simulation,
        pose=next_pose, rig_id=record.rig_id,
    )
    if balance_result["stable"] is not True or next_report["decision"] != "cleared_for_owner_review":
        raise BodyActionSafetyError(
            "Post-step safety check failed: "
            + ", ".join(next_report["reasons"] or ["body_balance_not_stable"])
        )

    record.safety_review = next_report
    record.execution_step += 1
    record.resulting_pose_revision = next_revision
    previous = record.execution_result or {
        "schema": "digital-life.body-action-result.v1",
        "steps_completed": 0, "step_results": [],
        "sandbox_only": True, "external_actuators_connected": False,
    }
    step_results = list(previous.get("step_results") or [])
    replan_lineage = record.plan.get("replan_lineage") if isinstance(record.plan, dict) else None
    ordinal_offset = replan_lineage.get("failed_step", 1) - 1 if isinstance(replan_lineage, dict) else 0
    step_results.append({
        "ordinal": ordinal_offset + record.execution_step,
        "body_pose_revision": next_revision,
        "control_status": result["control_status"],
        "balance_stable": balance_result["stable"],
        "stability_margin_m": balance_result["stability_margin_m"],
    })
    complete = record.execution_step >= record.plan["steps"]
    goal_progress_result = None
    if complete and linked_goal is not None:
        progress_delta = float(goal_progress_contract["progress_delta"])
        progress_before = float(linked_goal.progress)
        progress_after = round(min(1.0, progress_before + progress_delta), 8)
        if progress_delta <= 0.0 or progress_after <= progress_before or progress_after > 1.0:
            raise BodyActionPlanError("Verified goal progress delta is invalid")
        linked_goal.progress = progress_after
        if progress_after >= 1.0:
            linked_goal.status = "completed"
        linked_goal.updated_at = utc_now()
        goal_progress_result = {
            "goal_id": linked_goal.goal_id,
            "progress_before": progress_before,
            "progress_delta": round(progress_after - progress_before, 8),
            "progress_after": progress_after,
            "goal_status_after": linked_goal.status,
            "evidence_status": "server_verified_sandbox_body_action",
            "plan_id": record.plan_id,
            "final_pose_revision": next_revision,
            "completed_steps": record.execution_step,
            "total_steps": record.plan["steps"],
        }
    record.execution_result = {
        "schema": "digital-life.body-action-result.v1",
        "steps_completed": record.execution_step,
        "steps_total": record.plan["steps"],
        "step_results": step_results,
        "final_pose_revision": next_revision,
        "sandbox_only": True,
        "external_actuators_connected": False,
        "interruption": None,
        "goal_progress": goal_progress_result,
    }
    if complete:
        record.status = "executed"
        record.executed_at = utc_now()
    else:
        record.status = "running"
    return {
        "plan_id": record.plan_id, "status": record.status,
        "execution_step": record.execution_step,
        "steps_total": record.plan["steps"],
        "resulting_pose_revision": record.resulting_pose_revision,
        "execution_result": record.execution_result,
        "safety_review": record.safety_review,
        "external_actuators_connected": False,
    }


def _persist_body_action_failure_checkpoint(db, *, failed, error, interruption: str) -> dict:
    """在动作事务回滚后持久化失败证据；不会把部分执行提升为成功。"""
    previous = dict(failed.execution_result or {})
    raw_step_results = previous.get("step_results")
    step_results = raw_step_results if isinstance(raw_step_results, list) else []
    plan_document = failed.plan if isinstance(failed.plan, dict) else {}
    replan_lineage = plan_document.get("replan_lineage") if isinstance(plan_document.get("replan_lineage"), dict) else {}
    original_total_steps = replan_lineage.get("original_total_steps", plan_document.get("steps", 20))
    if isinstance(original_total_steps, bool) or not isinstance(original_total_steps, int) or original_total_steps < 1:
        original_total_steps = 20
    ordinal_offset = replan_lineage.get("failed_step", 1) - 1
    if isinstance(ordinal_offset, bool) or not isinstance(ordinal_offset, int) or ordinal_offset < 0:
        ordinal_offset = 0
    failed_step = min(max(ordinal_offset + failed.execution_step + 1, 1), original_total_steps)
    previous_completed = replan_lineage.get("completed_steps", [])
    if not isinstance(previous_completed, list):
        previous_completed = []
    completed_steps = sorted({
        value for value in previous_completed
        if isinstance(value, int) and not isinstance(value, bool) and 1 <= value < failed_step
    } | {
        item.get("ordinal")
        for item in step_results
        if isinstance(item, dict)
        and isinstance(item.get("ordinal"), int)
        and not isinstance(item.get("ordinal"), bool)
        and 1 <= item.get("ordinal") < failed_step
    })
    pose_revision = failed.resulting_pose_revision
    latest_pose_revision = db.scalar(
        select(BodyPoseRecord.revision)
        .where(
            BodyPoseRecord.rig_id == failed.rig_id,
            BodyPoseRecord.simulation_id == failed.simulation_id,
            BodyPoseRecord.entity_id == failed.entity_id,
        )
        .order_by(BodyPoseRecord.revision.desc())
        .limit(1)
    )
    if isinstance(latest_pose_revision, int) and not isinstance(latest_pose_revision, bool):
        pose_revision = latest_pose_revision
    if not isinstance(pose_revision, int) or isinstance(pose_revision, bool) or pose_revision < 0:
        pose_revision = failed.source_pose_revision
    simulation = db.get(SimulationSessionRecord, failed.simulation_id)
    world_state = simulation.world_state if simulation is not None and isinstance(simulation.world_state, dict) else {}
    world_revision = world_state.get("tick_index", 0)
    if isinstance(world_revision, bool) or not isinstance(world_revision, int) or world_revision < 0:
        world_revision = 0

    checkpoint = {
        "schema": "digital-life.body-action-failure-checkpoint.v1",
        "parent_plan_hash": failed.plan_sha256,
        "failed_step": failed_step,
        "failure_reason": str(error)[:2000],
        "completed_steps": completed_steps,
        "partial_success_checkpoints": [],
        "world_revision": world_revision,
        "pose_revision": pose_revision,
        "observed_outcome": {"status": "failed", "interruption": interruption},
        "overall_status": "failed",
        "full_success": False,
    }
    canonical = json.dumps(checkpoint, sort_keys=True, separators=(",", ":"), allow_nan=False)
    checkpoint["failure_checkpoint_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    candidate_id = str(uuid4())
    candidate = {
        "schema": "digital-life.body-action-failure-experience-candidate.v1",
        "source_type": "body_action_failure",
        "parent_plan_hash": failed.plan_sha256,
        "failure_checkpoint_hash": checkpoint["failure_checkpoint_hash"],
        "failed_step": failed_step,
        "failure_reason": checkpoint["failure_reason"],
        "completed_steps": completed_steps,
        "world_revision": world_revision,
        "pose_revision": pose_revision,
        "status": "candidate_pending_review",
        "promoted_to_confirmed_experience": False,
    }
    candidate_canonical = json.dumps(candidate, sort_keys=True, separators=(",", ":"), allow_nan=False)
    candidate_hash = hashlib.sha256(candidate_canonical.encode("utf-8")).hexdigest()
    candidate["candidate_id"] = candidate_id
    candidate["candidate_hash"] = candidate_hash

    db.add(BodyActionExperienceCandidateRecord(
        candidate_id=candidate_id,
        entity_id=failed.entity_id,
        plan_id=failed.plan_id,
        simulation_id=failed.simulation_id,
        parent_plan_hash=failed.plan_sha256,
        failure_checkpoint_hash=checkpoint["failure_checkpoint_hash"],
        candidate_sha256=candidate_hash,
        failed_step=failed_step,
        candidate=candidate,
        status="pending_review",
        created_by=failed.created_by,
        created_at=utc_now(),
    ))

    previous.setdefault("schema", "digital-life.body-action-result.v1")
    previous.setdefault("steps_completed", len(completed_steps))
    previous.setdefault("steps_total", original_total_steps)
    previous.setdefault("step_results", step_results)
    previous["final_pose_revision"] = pose_revision
    previous["failure"] = str(error)[:2000]
    previous["interruption"] = interruption
    previous["failure_checkpoint"] = checkpoint
    previous["failure_experience_candidate"] = candidate
    previous["failure_recovery_status"] = "awaiting_replan_review"
    return previous


@app.post("/api/v1/life/{entity_id}/body-action-plans/{plan_id}/execute")
def execute_body_action_plan(entity_id: str, plan_id: str, payload: BodyActionPlanExecute):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may execute body action plans")
        if life.status in {"PAUSED", "STOPPED"} or life.autonomy_enabled:
            raise HTTPException(status_code=409, detail="Life must be active and autonomy must remain disabled")
        record = db.scalar(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.plan_id == plan_id,
            BodyActionPlanRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Body action plan not found")
        if record.status != "approved" or record.reviewed_by != owner_id:
            raise HTTPException(status_code=409, detail="An owner-approved, unexecuted body action plan is required")
        if payload.approved_plan_sha256 != record.plan_sha256:
            raise HTTPException(status_code=409, detail="Execution hash does not match the approved plan")
        simulation = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == record.simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ).with_for_update())
        pose = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.rig_id == record.rig_id,
            BodyPoseRecord.simulation_id == record.simulation_id,
            BodyPoseRecord.entity_id == entity_id,
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))
        if simulation is None or pose is None:
            raise HTTPException(status_code=409, detail="Source simulation or body pose is unavailable")
        try:
            require_mhr_execution_credential(
                db, entity_id=entity_id, rig_id=record.rig_id, action_plan=record.plan,
            )
        except MhrExecutionAuthorizationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            verify_body_action_approval(
                record.plan, approved_plan_sha256=payload.approved_plan_sha256,
                current_pose_revision=pose.revision, simulation_status=simulation.status,
                life_status=life.status,
            )
            safety_report = _body_action_safety_report(
                db, plan=record.plan, life=life, simulation=simulation,
                pose=pose, rig_id=record.rig_id,
            )
            record.safety_review = safety_report
            if safety_report["decision"] != "cleared_for_owner_review":
                record.status = "blocked"
                db.commit()
                raise HTTPException(status_code=409, detail={
                    "message": "Body action blocked by independent safety gate",
                    "safety_review": safety_report,
                })
            record.status = "running"
            record.execution_step = 0
            record.resulting_pose_revision = pose.revision
            record.execution_result = {
                "schema": "digital-life.body-action-result.v1",
                "steps_completed": 0, "steps_total": record.plan["steps"],
                "step_results": [], "final_pose_revision": pose.revision,
                "sandbox_only": True, "external_actuators_connected": False,
                "interruption": None,
            }
            response = _advance_body_action_plan_step(
                db, record=record, life=life, simulation=simulation, pose=pose,
            )
            db.commit()
        except (BodyActionPlanError, BodyActionSafetyError, JointDynamicsError, BodyBalanceError, KeyError) as exc:
            db.rollback()
            failed = db.scalar(select(BodyActionPlanRecord).where(
                BodyActionPlanRecord.plan_id == plan_id,
                BodyActionPlanRecord.entity_id == entity_id,
            ).with_for_update())
            if failed is not None and failed.status in {"approved", "running"}:
                failed.status = "failed"
                failed.execution_result = _persist_body_action_failure_checkpoint(
                    db, failed=failed, error=exc, interruption="safety_or_execution_failure",
                )
                db.commit()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return response


@app.post("/api/v1/life/{entity_id}/body-action-plans/{plan_id}/continue")
def continue_body_action_plan(entity_id: str, plan_id: str, payload: BodyActionPlanExecute):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may continue body actions")
        if life.status in {"PAUSED", "STOPPED"} or life.autonomy_enabled:
            raise HTTPException(status_code=409, detail="Life must be active and autonomy must remain disabled")
        record = db.scalar(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.plan_id == plan_id,
            BodyActionPlanRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Body action plan not found")
        if record.status != "running" or record.reviewed_by != owner_id:
            raise HTTPException(status_code=409, detail="Only an active owner-approved body action can continue")
        if payload.expected_execution_step is None or payload.expected_execution_step != record.execution_step:
            raise HTTPException(status_code=409, detail="Body action checkpoint is stale; refresh the current execution step before continuing")
        if payload.approved_plan_sha256 != record.plan_sha256:
            raise HTTPException(status_code=409, detail="Continuation hash does not match the approved plan")
        simulation = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == record.simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ).with_for_update())
        pose = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.rig_id == record.rig_id,
            BodyPoseRecord.simulation_id == record.simulation_id,
            BodyPoseRecord.entity_id == entity_id,
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))
        if simulation is None or pose is None:
            raise HTTPException(status_code=409, detail="Execution checkpoint is unavailable")
        try:
            require_mhr_execution_credential(
                db, entity_id=entity_id, rig_id=record.rig_id, action_plan=record.plan,
            )
        except MhrExecutionAuthorizationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            response = _advance_body_action_plan_step(
                db, record=record, life=life, simulation=simulation, pose=pose,
            )
            db.commit()
        except (BodyActionPlanError, BodyActionSafetyError, JointDynamicsError, BodyBalanceError, KeyError) as exc:
            db.rollback()
            failed = db.scalar(select(BodyActionPlanRecord).where(
                BodyActionPlanRecord.plan_id == plan_id,
                BodyActionPlanRecord.entity_id == entity_id,
            ).with_for_update())
            if failed is not None and failed.status == "running":
                failed.status = "failed"
                failed.execution_result = _persist_body_action_failure_checkpoint(
                    db, failed=failed, error=exc, interruption="safety_or_execution_failure",
                )
                db.commit()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return response


@app.post("/api/v1/life/{entity_id}/body-action-plans/{plan_id}/pause")
def pause_body_action_plan(entity_id: str, plan_id: str):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may pause body actions")
        record = db.scalar(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.plan_id == plan_id,
            BodyActionPlanRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Body action plan not found")
        if record.status != "running" or record.reviewed_by != owner_id:
            raise HTTPException(status_code=409, detail="Only a running owner-approved action can be paused")
        record.status = "paused"
        progress = dict(record.execution_result or {})
        progress["interruption"] = "owner_paused"
        record.execution_result = progress
        db.commit()
        return {"plan_id": plan_id, "status": record.status, "execution_step": record.execution_step,
                "resulting_pose_revision": record.resulting_pose_revision, "execution_result": record.execution_result}


@app.post("/api/v1/life/{entity_id}/body-action-plans/{plan_id}/resume")
def resume_body_action_plan(entity_id: str, plan_id: str, payload: BodyActionPlanExecute):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may resume body actions")
        if life.status in {"PAUSED", "STOPPED"} or life.autonomy_enabled:
            raise HTTPException(status_code=409, detail="Life must be active and autonomy must remain disabled")
        record = db.scalar(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.plan_id == plan_id,
            BodyActionPlanRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Body action plan not found")
        if record.status != "paused" or record.reviewed_by != owner_id:
            raise HTTPException(status_code=409, detail="Only a paused owner-approved action can resume")
        if payload.expected_execution_step is None or payload.expected_execution_step != record.execution_step:
            raise HTTPException(status_code=409, detail="Body action checkpoint is stale; refresh the current execution step before resuming")
        if payload.approved_plan_sha256 != record.plan_sha256:
            raise HTTPException(status_code=409, detail="Resume hash does not match the approved plan")
        simulation = db.scalar(select(SimulationSessionRecord).where(
            SimulationSessionRecord.simulation_id == record.simulation_id,
            SimulationSessionRecord.entity_id == entity_id,
        ).with_for_update())
        pose = db.scalar(select(BodyPoseRecord).where(
            BodyPoseRecord.rig_id == record.rig_id,
            BodyPoseRecord.simulation_id == record.simulation_id,
            BodyPoseRecord.entity_id == entity_id,
        ).order_by(BodyPoseRecord.revision.desc()).limit(1))
        if simulation is None or pose is None:
            raise HTTPException(status_code=409, detail="Execution checkpoint is unavailable")
        try:
            require_mhr_execution_credential(
                db, entity_id=entity_id, rig_id=record.rig_id, action_plan=record.plan,
            )
        except MhrExecutionAuthorizationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            verify_body_action_approval(
                record.plan, approved_plan_sha256=payload.approved_plan_sha256,
                current_pose_revision=record.source_pose_revision,
                simulation_status=simulation.status, life_status=life.status,
            )
        except BodyActionPlanError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        expected_revision = record.resulting_pose_revision
        if pose.revision != expected_revision:
            record.status = "failed"
            progress = dict(record.execution_result or {})
            progress["failure"] = "Body pose changed while the action was paused"
            progress["interruption"] = "stale_checkpoint"
            record.execution_result = progress
            db.commit()
            raise HTTPException(status_code=409, detail="Body pose changed while the action was paused")
        step_plan = dict(record.plan)
        step_plan["expected_pose_revision"] = pose.revision
        safety_report = _body_action_safety_report(
            db, plan=step_plan, life=life, simulation=simulation,
            pose=pose, rig_id=record.rig_id,
        )
        record.safety_review = safety_report
        if safety_report["decision"] != "cleared_for_owner_review":
            record.status = "failed"
            progress = dict(record.execution_result or {})
            progress["failure"] = "Safety gate rejected resumed action: " + ", ".join(safety_report["reasons"])
            progress["interruption"] = "resume_safety_rejection"
            record.execution_result = progress
            db.commit()
            raise HTTPException(status_code=409, detail={"message": "Safety gate rejected resumed action", "safety_review": safety_report})
        record.status = "running"
        progress = dict(record.execution_result or {})
        progress["interruption"] = None
        record.execution_result = progress
        db.commit()
        return {"plan_id": plan_id, "status": record.status, "execution_step": record.execution_step,
                "steps_total": record.plan["steps"], "resulting_pose_revision": record.resulting_pose_revision,
                "execution_result": record.execution_result, "safety_review": record.safety_review}


@app.post("/api/v1/life/{entity_id}/body-action-plans/{plan_id}/cancel")
def cancel_body_action_plan(entity_id: str, plan_id: str):
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may cancel body actions")
        record = db.scalar(select(BodyActionPlanRecord).where(
            BodyActionPlanRecord.plan_id == plan_id,
            BodyActionPlanRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Body action plan not found")
        if record.status not in {"running", "paused"} or record.reviewed_by != owner_id:
            raise HTTPException(status_code=409, detail="Only a running or paused owner-approved action can be cancelled")
        record.status = "cancelled"
        progress = dict(record.execution_result or {})
        progress["interruption"] = "owner_cancelled"
        record.execution_result = progress
        db.commit()
        return {"plan_id": plan_id, "status": record.status, "execution_step": record.execution_step,
                "resulting_pose_revision": record.resulting_pose_revision, "execution_result": record.execution_result}


@app.post("/api/v1/life/{entity_id}/observations", response_model=MemoryState)
def record_observation(entity_id: str, observation: ObservationCreate):
    """Persist a sourced observation as an episodic memory without treating it as verified truth."""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        observed_at = observation.observed_at or utc_now()
        record = MemoryRecord(
            memory_id=str(uuid4()),
            entity_id=entity_id,
            memory_type="episodic",
            memory_tier="long_term",
            content=observation.content,
            importance=0.6,
            confidence=observation.confidence,
            source=f"observation:{observation.source}",
            occurred_at=observed_at,
            expires_at=None,
            context={
                "schema": "digital-life.observation.v1",
                "modality": observation.modality,
                "source": observation.source,
                "uncertainty": observation.uncertainty,
                "details": observation.details,
                "evidence_status": "unverified_observation",
            },
            is_archived=False,
            recall_count=0,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return MemoryState.model_validate(record)


@app.post("/api/v1/life/{entity_id}/memories", response_model=MemoryState)
def create_memory(entity_id: str, memory: MemoryCreate):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        values = memory.model_dump()
        # Client-supplied provenance and confidence are claims, not trusted evidence.
        # Keep the claimed source for audit, but assign authoritative trust metadata here.
        claimed_source = values["source"]
        values["source"] = "user_submitted"
        values["confidence"] = 0.5
        values["context"] = {
            **values["context"],
            "claimed_source": claimed_source,
            "evidence_status": "user_asserted_unverified",
            "reporter": "authenticated_user" if current_user_id.get() else "authenticated_api_client",
        }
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



_GOAL_DRIVE_WEIGHTS = {
    "survival": {"safety_need": 0.45, "energy_need": 0.35, "comfort_need": 0.20},
    "social": {"social_need": 0.80, "comfort_need": 0.20},
    "exploration": {"curiosity_drive": 0.75, "competence_drive": 0.25},
    "learning": {"curiosity_drive": 0.65, "competence_drive": 0.35},
    "maintenance": {"energy_need": 0.60, "comfort_need": 0.40},
    "user_directed": {"competence_drive": 0.60, "curiosity_drive": 0.40},
}


def _score_goal(goal: GoalRecord, drives: DriveStateRecord) -> dict:
    weights = _GOAL_DRIVE_WEIGHTS.get(goal.category, _GOAL_DRIVE_WEIGHTS["user_directed"])
    factors = {key: float(getattr(drives, key)) for key in weights}
    alignment = sum(factors[key] * weight for key, weight in weights.items())
    base_priority = float(goal.priority)
    score = max(0.0, min(1.0, 0.35 * base_priority + 0.65 * alignment))
    return {
        "score": round(score, 6),
        "drive_alignment": round(alignment, 6),
        "base_priority": round(0.35 * base_priority, 6),
        "factors": {key: round(value, 6) for key, value in factors.items()},
        "rationale": (
            f"{goal.category} goal: 35% user-set priority and 65% weighted drive alignment; "
            f"drive revision {drives.revision}."
        ),
    }


_GOAL_TRANSITIONS = {
    "proposed": {"active", "paused", "completed", "abandoned"},
    "active": {"paused", "completed", "abandoned"},
    "paused": {"active", "completed", "abandoned"},
    "completed": set(),
    "abandoned": set(),
}
_PLANNING_ACTIONS = _ALLOWED_ACTIONS | {"THINK", "RECALL_MEMORY", "OBSERVE", "ASK_USER", "WAIT", "SPEAK"}


@app.post("/api/v1/life/{entity_id}/goals", response_model=GoalState)
def create_goal(entity_id: str, goal: GoalCreate):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        record = GoalRecord(
            goal_id=str(uuid4()),
            entity_id=entity_id,
            **goal.model_dump(),
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return GoalState.model_validate(record)


@app.get("/api/v1/life/{entity_id}/goals", response_model=list[GoalState])
def list_goals(
    entity_id: str,
    status: Literal["proposed", "active", "paused", "completed", "abandoned"] | None = None,
    limit: int = Query(default=50, ge=1, le=100),
):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        statement = select(GoalRecord).where(GoalRecord.entity_id == entity_id)
        if status:
            statement = statement.where(GoalRecord.status == status)
        statement = statement.order_by(GoalRecord.priority.desc(), GoalRecord.created_at.desc()).limit(limit)
        return [GoalState.model_validate(record) for record in db.scalars(statement).all()]


@app.patch("/api/v1/life/{entity_id}/goals/{goal_id}", response_model=GoalState)
def update_goal(entity_id: str, goal_id: str, update: GoalUpdate):
    changes = update.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="At least one goal field must be updated")
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=422, detail="Goal update fields cannot be null")
    with SessionLocal() as db:
        _get_life(db, entity_id)
        record = db.scalar(select(GoalRecord).where(
            GoalRecord.goal_id == goal_id,
            GoalRecord.entity_id == entity_id,
        ).with_for_update())
        if record is None:
            raise HTTPException(status_code=404, detail="Goal not found")
        if "status" in changes and changes["status"] != record.status:
            if changes["status"] not in _GOAL_TRANSITIONS[record.status]:
                raise HTTPException(status_code=409, detail="Invalid goal status transition")
        if changes.get("status") == "completed":
            changes["progress"] = 1.0
        for key, value in changes.items():
            setattr(record, key, value)
        record.updated_at = utc_now()
        db.commit()
        db.refresh(record)
        return GoalState.model_validate(record)


@app.get("/api/v1/life/{entity_id}/goals/recommendations", response_model=list[GoalRecommendation])
def recommend_goals(entity_id: str, limit: int = Query(default=20, ge=1, le=100)):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        drives = db.get(DriveStateRecord, entity_id)
        if drives is None:
            drives = DriveStateRecord(entity_id=entity_id)
            db.add(drives)
            db.commit()
            db.refresh(drives)
        goals = db.scalars(
            select(GoalRecord)
            .where(
                GoalRecord.entity_id == entity_id,
                GoalRecord.status.in_({"proposed", "active"}),
            )
        ).all()
        ranked = []
        for goal in goals:
            scored = _score_goal(goal, drives)
            ranked.append(GoalRecommendation(
                goal=GoalState.model_validate(goal),
                score=scored["score"],
                drive_alignment=scored["drive_alignment"],
                base_priority=scored["base_priority"],
                drive_revision=drives.revision,
                factors=scored["factors"],
                rationale=scored["rationale"],
            ))
        ranked.sort(key=lambda item: (-item.score, -item.goal.priority, item.goal.goal_id))
        return ranked[:limit]


@app.post("/api/v1/life/{entity_id}/plans", response_model=PlanState)
def create_plan(entity_id: str, plan: PlanCreate):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        if plan.goal_id is not None:
            goal = db.scalar(select(GoalRecord).where(
                GoalRecord.goal_id == plan.goal_id,
                GoalRecord.entity_id == entity_id,
            ))
            if goal is None:
                raise HTTPException(status_code=404, detail="Goal not found for this life entity")
        invalid_actions = sorted({step.action.upper() for step in plan.steps} - _PLANNING_ACTIONS)
        if invalid_actions:
            raise HTTPException(status_code=422, detail=f"Unsupported planning actions: {', '.join(invalid_actions)}")
        record = PlanRecord(
            plan_id=str(uuid4()),
            entity_id=entity_id,
            goal_id=plan.goal_id,
            title=plan.title,
            rationale=plan.rationale,
            confidence=plan.confidence,
            status="draft",
            approval_required=True,
            steps=[
                PlanStepRecord(
                    step_id=str(uuid4()),
                    ordinal=index,
                    action=step.action.upper(),
                    description=step.description,
                    parameters=step.parameters,
                    status="pending",
                    requires_approval=True,
                )
                for index, step in enumerate(plan.steps)
            ],
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return PlanState.model_validate(record)


@app.get("/api/v1/life/{entity_id}/plans", response_model=list[PlanState])
def list_plans(
    entity_id: str,
    status: Literal["draft", "awaiting_approval", "approved", "running", "completed", "failed", "cancelled"] | None = None,
    limit: int = Query(default=50, ge=1, le=100),
):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        statement = select(PlanRecord).options(selectinload(PlanRecord.steps)).where(
            PlanRecord.entity_id == entity_id
        )
        if status:
            statement = statement.where(PlanRecord.status == status)
        statement = statement.order_by(PlanRecord.created_at.desc()).limit(limit)
        return [PlanState.model_validate(record) for record in db.scalars(statement).all()]




@app.post("/api/v1/life/{entity_id}/plans/{plan_id}/review")
def review_plan(entity_id: str, plan_id: str, payload: PlanReviewCreate):
    """Record the owner's one-time plan decision; approval never starts execution."""
    reviewer_id = current_user_id.get()
    if reviewer_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")

    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != reviewer_id:
            raise HTTPException(status_code=403, detail="Only the owning account may review plans")
        plan = db.scalar(
            select(PlanRecord)
            .options(selectinload(PlanRecord.steps))
            .where(PlanRecord.plan_id == plan_id, PlanRecord.entity_id == entity_id)
            .with_for_update()
        )
        if plan is None:
            raise HTTPException(status_code=404, detail="Plan not found")
        if plan.status != "draft" or plan.approval_required is not True:
            raise HTTPException(status_code=409, detail="Only an unreviewed draft plan can be reviewed")
        existing = db.scalar(select(PlanReviewRecord).where(PlanReviewRecord.plan_id == plan_id))
        if existing is not None:
            raise HTTPException(status_code=409, detail="A review already exists for this plan")

        now = utc_now()
        review = PlanReviewRecord(
            review_id=str(uuid4()),
            plan_id=plan_id,
            entity_id=entity_id,
            reviewer_id=reviewer_id,
            decision=payload.decision,
            note=payload.note.strip(),
            created_at=now,
        )
        db.add(review)
        if payload.decision == "approved":
            plan.status = "approved"
            plan.approval_required = False
            for step in plan.steps:
                step.requires_approval = False
        else:
            plan.status = "cancelled"
            plan.approval_required = False
            for step in plan.steps:
                step.status = "skipped"
        plan.updated_at = now
        db.commit()
        db.refresh(review)
        return {
            "review_id": review.review_id,
            "plan_id": review.plan_id,
            "entity_id": review.entity_id,
            "reviewer_id": review.reviewer_id,
            "decision": review.decision,
            "note": review.note,
            "created_at": review.created_at,
            "plan_status": plan.status,
            "approval_required": plan.approval_required,
            "execution_started": False,
            "side_effects_performed": False,
        }


@app.get("/api/v1/life/{entity_id}/plans/{plan_id}/execution-preflight")
def plan_execution_preflight(entity_id: str, plan_id: str):
    """Report whether a reviewed plan fits the current simulated MHR executor contract; never dispatches actions."""
    reviewer_id = current_user_id.get()
    if reviewer_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")

    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != reviewer_id:
            raise HTTPException(status_code=403, detail="Only the owning account may inspect execution readiness")
        plan = db.scalar(
            select(PlanRecord)
            .options(selectinload(PlanRecord.steps))
            .where(PlanRecord.plan_id == plan_id, PlanRecord.entity_id == entity_id)
        )
        if plan is None:
            raise HTTPException(status_code=404, detail="Plan not found")
        review = db.scalar(
            select(PlanReviewRecord).where(
                PlanReviewRecord.plan_id == plan_id,
                PlanReviewRecord.entity_id == entity_id,
            )
        )

        blockers: list[str] = [
            "server_side_action_dispatcher_not_available",
        ]
        if plan.status != "approved" or plan.approval_required:
            blockers.append("plan_not_owner_approved")
        if review is None or review.decision != "approved" or review.reviewer_id != reviewer_id:
            blockers.append("owner_approval_audit_missing")
        if life.status in {"PAUSED", "STOPPED"}:
            blockers.append(f"life_state_{life.status.lower()}")
        if life.execution_status in {"queued", "running", "paused"}:
            blockers.append("another_execution_is_active")
        if life.autonomy_enabled:
            blockers.append("autonomy_must_remain_disabled")
        if not plan.steps:
            blockers.append("plan_has_no_steps")

        step_results = []
        for step in plan.steps:
            step_blockers = []
            if step.action not in _ALLOWED_ACTIONS:
                step_blockers.append("action_not_supported_by_mhr_runtime")
            if step.parameters:
                step_blockers.append("action_parameters_not_supported_by_current_runtime")
            if step.requires_approval:
                step_blockers.append("step_approval_required")
            if step.status != "pending":
                step_blockers.append("step_not_pending")
            step_results.append({
                "step_id": step.step_id,
                "ordinal": step.ordinal,
                "action": step.action,
                "ready": not step_blockers,
                "blockers": step_blockers,
            })
            blockers.extend(f"step_{step.ordinal}:{reason}" for reason in step_blockers)

        return {
            "entity_id": entity_id,
            "plan_id": plan_id,
            "plan_status": plan.status,
            "ready": not blockers,
            "execution_started": False,
            "side_effects_performed": False,
            "autonomy_enabled": life.autonomy_enabled,
            "blockers": blockers,
            "steps": step_results,
            "executor_contract": "unavailable_until_server_dispatcher_is_implemented",
        }


@app.post("/api/v1/life/{entity_id}/plans/{plan_id}/execute")
def start_plan_execution(entity_id: str, plan_id: str):
    """拒绝创建伪运行记录，直到服务端动作分发器与独立结果验证实现。"""
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")

    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_id:
            raise HTTPException(status_code=403, detail="Only the owning account may execute this plan")
        plan = db.scalar(
            select(PlanRecord)
            .where(PlanRecord.plan_id == plan_id, PlanRecord.entity_id == entity_id)
        )
        if plan is None:
            raise HTTPException(status_code=404, detail="Plan not found")
        review = db.scalar(select(PlanReviewRecord).where(
            PlanReviewRecord.plan_id == plan_id,
            PlanReviewRecord.entity_id == entity_id,
        ))
        if plan.status != "approved" or plan.approval_required or review is None or review.decision != "approved" or review.reviewer_id != owner_id:
            raise HTTPException(status_code=409, detail="A valid owner approval is required")
        raise HTTPException(
            status_code=409,
            detail=(
                "Plan execution is not available: the server-side action dispatcher and "
                "independently verified execution-result pipeline have not been implemented. "
                "No execution was started and no action was dispatched."
            ),
        )


@app.post("/api/v1/life/{entity_id}/plans/{plan_id}/executions/{execution_id}/step-result")
def report_plan_step_result(entity_id: str, plan_id: str, execution_id: str, payload: PlanStepResultCreate):
    """拒绝客户端自报步骤结果，直到可信服务端执行器接管结果写入。"""
    owner_id = current_user_id.get()
    if owner_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")
    raise HTTPException(
        status_code=409,
        detail=(
            "Client-reported plan step outcomes are disabled until the server-side action dispatcher "
            "and independently verified execution-result pipeline are implemented. "
            "No plan, step, execution, or life state was changed."
        ),
    )


@app.post("/api/v1/life/{entity_id}/cognition/cycles")
async def run_cognition_cycle(entity_id: str, payload: CognitionCycleCreate):
    """Run a proposal-only cognition cycle for the authenticated life owner."""
    try:
        model_by_role = json.loads(os.getenv("AI_AGENT_MODELS_JSON", "{}"))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=503, detail="AI_AGENT_MODELS_JSON must be valid JSON") from exc
    required_roles = {"perception", "memory", "planner", "safety", "reflection"}
    if not isinstance(model_by_role, dict) or not required_roles.issubset(model_by_role) or any(
        not isinstance(model_by_role[role], str) or not model_by_role[role]
        for role in required_roles
    ):
        raise HTTPException(
            status_code=503,
            detail="All five AI agent models must be configured in AI_AGENT_MODELS_JSON",
        )

    try:
        router = build_router_from_environment()
        service = CognitionService(router, model_by_role=model_by_role)
        with SessionLocal() as db:
            _get_life(db, entity_id)
            result = await service.run_cycle(
                db,
                entity_id=entity_id,
                objective=payload.objective,
                observations=payload.observations,
                outcome=payload.outcome,
            )
            return result.model_dump(mode="json")
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Cognition provider failed; inspect the persisted cycle audit",
        ) from exc


@app.get("/api/v1/life/{entity_id}/cognition/cycles/{cycle_id}")
def get_cognition_cycle(entity_id: str, cycle_id: str):
    """Read a cognition audit, scoped to the authenticated life owner."""
    with SessionLocal() as db:
        _get_life(db, entity_id)
        audit = read_cycle_audit(db, entity_id=entity_id, cycle_id=cycle_id)
        if audit is None:
            raise HTTPException(status_code=404, detail="Cognition cycle not found")
        return audit




@app.post("/api/v1/life/{entity_id}/cognition/proposals/{proposal_id}/plan", response_model=PlanState)
def create_plan_from_cognition_proposal(entity_id: str, proposal_id: str):
    """Convert jointly owner-approved planner and safety proposals into a draft only."""
    with SessionLocal() as db:
        _get_life(db, entity_id, lock=True)
        planner = db.scalar(
            select(AgentProposalRecord)
            .where(
                AgentProposalRecord.proposal_id == proposal_id,
                AgentProposalRecord.entity_id == entity_id,
                AgentProposalRecord.role == "planner",
            )
            .with_for_update()
        )
        if planner is None:
            raise HTTPException(status_code=404, detail="Planner proposal not found")
        if planner.status != "completed" or planner.proposal is None:
            raise HTTPException(status_code=409, detail="Planner proposal is not complete")
        if planner.review_status != "approved":
            raise HTTPException(status_code=409, detail="Planner proposal requires owner approval")

        cycle = db.get(AgentCycleRecord, planner.cycle_id)
        deterministic_review = (
            cycle.context_snapshot.get("deterministic_safety_review")
            if cycle is not None and isinstance(cycle.context_snapshot, dict)
            else None
        )
        if (
            not isinstance(deterministic_review, dict)
            or deterministic_review.get("schema") != "digital-life.cognition-action-safety.v1"
            or deterministic_review.get("decision") != "cleared_for_owner_review"
            or deterministic_review.get("plan_creation_authorized") is not True
            or deterministic_review.get("execution_authorized") is not False
            or deterministic_review.get("proposal_sha256") != cognition_proposal_sha256(planner.proposal)
        ):
            raise HTTPException(
                status_code=409,
                detail="A passing deterministic cognition safety review is required before draft-plan creation",
            )

        safety = db.scalar(
            select(AgentProposalRecord)
            .where(
                AgentProposalRecord.cycle_id == planner.cycle_id,
                AgentProposalRecord.entity_id == entity_id,
                AgentProposalRecord.role == "safety",
                AgentProposalRecord.status == "completed",
            )
            .with_for_update()
        )
        if safety is None or safety.review_status != "approved":
            raise HTTPException(status_code=409, detail="The safety proposal must also be approved by the owner")

        existing = db.scalar(
            select(PlanRecord).where(PlanRecord.source_proposal_id == proposal_id)
        )
        if existing is not None:
            raise HTTPException(status_code=409, detail="A plan already exists for this cognition proposal")

        try:
            proposal = AgentProposal.model_validate(planner.proposal)
        except Exception as exc:
            raise HTTPException(status_code=422, detail="Stored planner proposal is invalid") from exc
        if proposal.role != "planner" or proposal.requires_human_review is not True or proposal.side_effects_allowed is not False:
            raise HTTPException(status_code=422, detail="Planner proposal does not satisfy the safe proposal contract")
        if not proposal.plan_steps:
            raise HTTPException(status_code=422, detail="Planner proposal contains no plan steps")

        invalid_actions = sorted(
            {step.action.upper() for step in proposal.plan_steps} - _PLANNING_ACTIONS
        )
        if invalid_actions:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported planning actions: {', '.join(invalid_actions)}",
            )

        record = PlanRecord(
            plan_id=str(uuid4()),
            entity_id=entity_id,
            goal_id=None,
            source_proposal_id=proposal_id,
            title=proposal.summary[:200],
            rationale=f"Derived from owner-approved cognition proposal {proposal_id}. {proposal.summary}",
            confidence=proposal.confidence,
            status="draft",
            approval_required=True,
            steps=[
                PlanStepRecord(
                    step_id=str(uuid4()),
                    ordinal=index,
                    action=step.action.upper(),
                    description=step.description,
                    parameters=step.parameters,
                    status="pending",
                    requires_approval=True,
                )
                for index, step in enumerate(proposal.plan_steps)
            ],
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return PlanState.model_validate(record)


@app.post("/api/v1/life/{entity_id}/cognition/proposals/{proposal_id}/review")
def review_cognition_proposal(entity_id: str, proposal_id: str, payload: CognitionProposalReviewCreate):
    """Record one immutable owner decision; approval never executes a proposal."""
    reviewer_id = current_user_id.get()
    if reviewer_id is None:
        raise HTTPException(status_code=403, detail="An authenticated owner account is required")

    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != reviewer_id:
            raise HTTPException(status_code=403, detail="Only the owning account may review proposals")
        proposal = db.scalar(
            select(AgentProposalRecord)
            .where(
                AgentProposalRecord.proposal_id == proposal_id,
                AgentProposalRecord.entity_id == entity_id,
            )
            .with_for_update()
        )
        if proposal is None:
            raise HTTPException(status_code=404, detail="Cognition proposal not found")
        if proposal.status != "completed" or proposal.proposal is None:
            raise HTTPException(status_code=409, detail="Only completed proposals can be reviewed")
        if proposal.review_status != "pending":
            raise HTTPException(status_code=409, detail="Cognition proposal has already been reviewed")
        existing = db.scalar(
            select(AgentProposalReviewRecord).where(AgentProposalReviewRecord.proposal_id == proposal_id)
        )
        if existing is not None:
            raise HTTPException(status_code=409, detail="A review already exists for this proposal")

        now = utc_now()
        review = AgentProposalReviewRecord(
            review_id=str(uuid4()),
            proposal_id=proposal_id,
            entity_id=entity_id,
            reviewer_id=reviewer_id,
            decision=payload.decision,
            note=payload.note.strip(),
            created_at=now,
        )
        db.add(review)
        proposal.review_status = payload.decision
        proposal.reviewed_by = reviewer_id
        proposal.review_note = payload.note.strip()
        proposal.reviewed_at = now
        db.commit()
        db.refresh(review)
        return {
            "review_id": review.review_id,
            "proposal_id": review.proposal_id,
            "entity_id": review.entity_id,
            "reviewer_id": review.reviewer_id,
            "decision": review.decision,
            "note": review.note,
            "created_at": review.created_at,
            "side_effects_performed": False,
            "plan_created": False,
        }


@app.get("/api/v1/life/{entity_id}/drives", response_model=DriveState)
def get_drives(entity_id: str):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        state = db.get(DriveStateRecord, entity_id)
        if state is None:
            state = DriveStateRecord(entity_id=entity_id)
            db.add(state)
            db.commit()
            db.refresh(state)
        return DriveState.model_validate(state)


@app.patch("/api/v1/life/{entity_id}/drives", response_model=DriveState)
def update_drives(entity_id: str, update: DriveUpdate):
    changes = update.model_dump(exclude={"reason", "source"}, exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="At least one drive value must be updated")
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=422, detail="Drive values cannot be null")

    with SessionLocal() as db:
        _get_life(db, entity_id)
        state = db.scalar(select(DriveStateRecord).where(
            DriveStateRecord.entity_id == entity_id
        ).with_for_update())
        if state is None:
            state = DriveStateRecord(entity_id=entity_id)
            db.add(state)
            db.flush()
        for key, value in changes.items():
            setattr(state, key, value)
        state.revision += 1
        state.updated_at = utc_now()
        snapshot = {
            "energy_need": state.energy_need,
            "social_need": state.social_need,
            "safety_need": state.safety_need,
            "comfort_need": state.comfort_need,
            "curiosity_drive": state.curiosity_drive,
            "competence_drive": state.competence_drive,
        }
        db.add(DriveEventRecord(
            event_id=str(uuid4()),
            entity_id=entity_id,
            revision=state.revision,
            reason=update.reason,
            source=update.source,
            changes=changes,
            snapshot=snapshot,
        ))
        db.commit()
        db.refresh(state)
        return DriveState.model_validate(state)


@app.get("/api/v1/life/{entity_id}/drives/events", response_model=list[DriveEventState])
def list_drive_events(
    entity_id: str,
    limit: int = Query(default=50, ge=1, le=100),
):
    with SessionLocal() as db:
        _get_life(db, entity_id)
        statement = select(DriveEventRecord).where(
            DriveEventRecord.entity_id == entity_id
        ).order_by(DriveEventRecord.revision.desc()).limit(limit)
        return [DriveEventState.model_validate(event) for event in db.scalars(statement).all()]

class MhrRuntimePrincipalProvisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    simulation_id: str = Field(min_length=1, max_length=128)
    rig_id: str = Field(min_length=1, max_length=128)
    scopes: list[Literal["pose_frame:write"]] = Field(min_length=1, max_length=1)
    expires_at: datetime | None = None


class MhrRuntimeKeyProvisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key_id: str = Field(min_length=1, max_length=128)
    expires_at: datetime | None = None


class MhrRuntimeRevocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)


def _require_mhr_runtime_admin(request: Request) -> str:
    raw_keyring = os.getenv("MHR_RUNTIME_ADMIN_KEYRING_JSON", "")
    if not raw_keyring:
        raise HTTPException(status_code=503, detail="MHR Runtime 独立管理员认证未配置")
    try:
        keyring = parse_runtime_admin_keyring_json(raw_keyring)
    except MhrRuntimeAdminAuthError as exc:
        raise HTTPException(status_code=503, detail="MHR Runtime 独立管理员认证配置无效") from exc
    try:
        return authenticate_runtime_admin_authorization(
            request.headers.get("x-mhr-runtime-admin-authorization", ""), keyring
        )
    except MhrRuntimeAdminAuthError as exc:
        raise HTTPException(
            status_code=401,
            detail="需要有效的独立 MHR Runtime 管理员令牌",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def _require_mhr_runtime_life_owner(db, entity_id: str) -> LifeRecord:
    owner_id = current_user_id.get()
    if not owner_id:
        raise HTTPException(status_code=401, detail="Runtime 管理操作必须使用 Life 所有者用户会话")
    # 查找时不先套用 _get_life 的 owner filter，以便对 ownerless 记录执行显式拒绝；
    # 对其他用户拥有的 Life 仍返回 404，保持现有跨用户资源隐藏策略。
    life = db.scalar(
        select(LifeRecord).where(LifeRecord.entity_id == entity_id).with_for_update()
    )
    if life is None:
        raise HTTPException(status_code=404, detail="Digital life not found")
    if life.owner_user_id is None:
        raise HTTPException(status_code=403, detail="ownerless Life 尚未建立显式迁移授权，拒绝 Runtime 管理操作")
    if life.owner_user_id != owner_id:
        raise HTTPException(status_code=404, detail="Digital life not found")
    return life


@app.post("/api/v1/mhr-runtime-admin/lives/{entity_id}/principals", status_code=201)
def provision_mhr_runtime_principal(
    entity_id: str, payload: MhrRuntimePrincipalProvisionRequest, request: Request
):
    operator_id = _require_mhr_runtime_admin(request)
    with SessionLocal() as db:
        _require_mhr_runtime_life_owner(db, entity_id)
        runtime_id = "mhr-" + uuid4().hex
        try:
            record = register_runtime_principal(
                db, runtime_id=runtime_id, entity_id=entity_id,
                simulation_id=payload.simulation_id, rig_id=payload.rig_id,
                scopes=list(payload.scopes), actor_type="admin_operator",
                actor_id=operator_id, expires_at=payload.expires_at,
            )
            db.commit()
            return {
                "runtime_id": record.runtime_id, "entity_id": record.entity_id,
                "simulation_id": record.simulation_id, "rig_id": record.rig_id,
                "scopes": record.scopes, "status": record.status,
                "expires_at": record.expires_at,
            }
        except MhrRuntimePrincipalError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/keys", status_code=201)
def provision_mhr_runtime_key(
    entity_id: str, runtime_id: str, payload: MhrRuntimeKeyProvisionRequest, request: Request
):
    operator_id = _require_mhr_runtime_admin(request)
    try:
        keyring = parse_keyring_json(os.getenv("MHR_RUNTIME_HMAC_KEYRING_JSON", ""))
    except MhrRuntimeAuthConfigError as exc:
        raise HTTPException(status_code=503, detail="Runtime HMAC 密钥配置缺失或无效") from exc
    runtime_key = keyring.get((runtime_id, payload.key_id))
    if runtime_key is None:
        raise HTTPException(status_code=409, detail="部署密钥环中不存在对应 runtime_id/key_id")
    with SessionLocal() as db:
        _require_mhr_runtime_life_owner(db, entity_id)
        principal = db.get(MhrRuntimePrincipalRecord, runtime_id)
        if principal is None or principal.entity_id != entity_id:
            raise HTTPException(status_code=404, detail="Runtime 主体不存在或不属于指定 Life")
        try:
            record = register_runtime_key(
                db, runtime_id=runtime_id, key_id=payload.key_id,
                secret=runtime_key.secret, actor_type="admin_operator",
                actor_id=operator_id, expires_at=payload.expires_at,
            )
            db.commit()
            return {
                "runtime_id": record.runtime_id, "key_id": record.key_id,
                "secret_fingerprint": record.secret_fingerprint,
                "status": record.status, "expires_at": record.expires_at,
            }
        except MhrRuntimePrincipalError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/revoke")
def revoke_mhr_runtime_principal_endpoint(
    entity_id: str, runtime_id: str, payload: MhrRuntimeRevocationRequest, request: Request
):
    operator_id = _require_mhr_runtime_admin(request)
    with SessionLocal() as db:
        _require_mhr_runtime_life_owner(db, entity_id)
        principal = db.get(MhrRuntimePrincipalRecord, runtime_id)
        if principal is None or principal.entity_id != entity_id:
            raise HTTPException(status_code=404, detail="Runtime 主体不存在或不属于指定 Life")
        try:
            record = revoke_runtime_principal(
                db, runtime_id=runtime_id, reason=payload.reason,
                actor_type="admin_operator", actor_id=operator_id,
            )
            db.commit()
            return {"runtime_id": record.runtime_id, "status": record.status, "revoked_at": record.revoked_at}
        except MhrRuntimePrincipalError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/keys/{key_id}/revoke")
def revoke_mhr_runtime_key_endpoint(
    entity_id: str, runtime_id: str, key_id: str,
    payload: MhrRuntimeRevocationRequest, request: Request,
):
    operator_id = _require_mhr_runtime_admin(request)
    with SessionLocal() as db:
        _require_mhr_runtime_life_owner(db, entity_id)
        principal = db.get(MhrRuntimePrincipalRecord, runtime_id)
        if principal is None or principal.entity_id != entity_id:
            raise HTTPException(status_code=404, detail="Runtime 主体不存在或不属于指定 Life")
        try:
            record = revoke_runtime_key(
                db, runtime_id=runtime_id, key_id=key_id,
                reason=payload.reason, actor_type="admin_operator",
                actor_id=operator_id,
            )
            db.commit()
            return {"runtime_id": record.runtime_id, "key_id": record.key_id, "status": record.status, "revoked_at": record.revoked_at}
        except MhrRuntimePrincipalError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc


def _record_muscle_experimental_data_access(
    db,
    *,
    entity_id: str,
    dataset_id: str,
    actor_user_id: str,
    action: str,
    file_id: str | None = None,
    file_sha256: str | None = None,
    byte_length: int | None = None,
    details: dict | None = None,
) -> None:
    db.add(MuscleExperimentalDataAccessEventRecord(
        event_id=str(uuid4()),
        entity_id=entity_id,
        dataset_id=dataset_id,
        file_id=file_id,
        actor_user_id=actor_user_id,
        action=action,
        file_sha256=file_sha256,
        byte_length=byte_length,
        details_json=details or {},
        created_at=utc_now(),
    ))


def _muscle_experimental_data_file_store() -> MuscleExperimentalDataFileStore:
    root = os.getenv(
        "MUSCLE_EXPERIMENTAL_DATA_ROOT",
        "/var/lib/my-digital-life/muscle-experimental-data",
    )
    return MuscleExperimentalDataFileStore(root)


@app.post(
    "/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/files",
    status_code=201,
)
async def upload_muscle_experimental_data_file(
    entity_id: str,
    dataset_id: str,
    file_role: Literal[
        "raw_measurement", "protocol", "calibration", "metadata",
        "processed_derivative", "analysis_code",
    ] = Form(...),
    file: UploadFile = File(...),
    content_encoding: str | None = Form(default=None),
    derived_from_file_id: str | None = Form(default=None),
    processing_code_commit: str | None = Form(default=None),
    processing_parameters_json: str = Form(default="{}"),
):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        await file.close()
        raise HTTPException(status_code=401, detail="实验数据文件上传必须使用 Life 所有者用户会话")
    if len(processing_parameters_json.encode("utf-8")) > 64 * 1024:
        await file.close()
        raise HTTPException(status_code=413, detail="处理参数超过 64 KiB 限制")
    try:
        processing_parameters = json.loads(processing_parameters_json)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        await file.close()
        raise HTTPException(status_code=422, detail="处理参数必须是有效 JSON 对象") from exc
    content = bytearray()
    try:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            if len(content) + len(chunk) > 100 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="实验数据文件超过 100 MiB 限制")
            content.extend(chunk)
    finally:
        await file.close()
    if not content:
        raise HTTPException(status_code=422, detail="实验数据文件不能为空")

    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_user_id:
            raise HTTPException(status_code=404, detail="Life 不存在或不属于当前用户")
        dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
            MuscleExperimentalDatasetRecord.dataset_id == dataset_id,
            MuscleExperimentalDatasetRecord.entity_id == entity_id,
            MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
        ).with_for_update())
        if dataset is None:
            raise HTTPException(status_code=404, detail="实验数据集不存在或不属于当前 Life")
        try:
            record = register_experimental_data_file(
                db,
                _muscle_experimental_data_file_store(),
                dataset_id=dataset_id,
                uploader_user_id=owner_user_id,
                original_filename=file.filename or "",
                file_role=file_role,
                content=bytes(content),
                media_type=file.content_type,
                content_encoding=content_encoding,
                derived_from_file_id=derived_from_file_id,
                processing_code_commit=processing_code_commit,
                processing_parameters=processing_parameters,
            )
            _record_muscle_experimental_data_access(
                db, entity_id=entity_id, dataset_id=dataset_id,
                actor_user_id=owner_user_id, action="file_uploaded",
                file_id=record.file_id, file_sha256=record.sha256,
                byte_length=record.byte_length,
                details={"file_role": record.file_role},
            )
            db.commit()
            db.refresh(record)
            return {
                "file_id": record.file_id,
                "dataset_id": record.dataset_id,
                "original_filename": record.original_filename,
                "file_role": record.file_role,
                "sha256": record.sha256,
                "byte_length": record.byte_length,
                "media_type": record.media_type,
                "content_encoding": record.content_encoding,
                "derived_from_file_id": record.derived_from_file_id,
                "processing_code_commit": record.processing_code_commit,
                "status": record.status,
                "created_at": record.created_at,
            }
        except MuscleExperimentalDataFileError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="实验数据文件登记发生并发冲突") from exc


@app.get("/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/files")
def list_muscle_experimental_data_files(entity_id: str, dataset_id: str):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="读取实验数据文件必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_user_id:
            raise HTTPException(status_code=404, detail="Life 不存在或不属于当前用户")
        try:
            records = list_experimental_data_files(
                db, dataset_id=dataset_id, owner_user_id=owner_user_id,
            )
        except MuscleExperimentalDataFileError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        dataset = db.get(MuscleExperimentalDatasetRecord, dataset_id)
        if dataset is None or dataset.entity_id != entity_id:
            raise HTTPException(status_code=404, detail="实验数据集不存在或不属于当前 Life")
        _record_muscle_experimental_data_access(
            db, entity_id=entity_id, dataset_id=dataset_id,
            actor_user_id=owner_user_id, action="file_listed",
            details={"result_count": len(records)},
        )
        db.commit()
        return [{
            "file_id": item.file_id,
            "dataset_id": item.dataset_id,
            "original_filename": item.original_filename,
            "file_role": item.file_role,
            "sha256": item.sha256,
            "byte_length": item.byte_length,
            "media_type": item.media_type,
            "content_encoding": item.content_encoding,
            "derived_from_file_id": item.derived_from_file_id,
            "processing_code_commit": item.processing_code_commit,
            "status": item.status,
            "created_at": item.created_at,
        } for item in records]


@app.get("/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/files/{file_id}/content")
def download_muscle_experimental_data_file(entity_id: str, dataset_id: str, file_id: str):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="下载实验数据文件必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_user_id:
            raise HTTPException(status_code=404, detail="Life 不存在或不属于当前用户")
        dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
            MuscleExperimentalDatasetRecord.dataset_id == dataset_id,
            MuscleExperimentalDatasetRecord.entity_id == entity_id,
            MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
        ))
        if dataset is None:
            raise HTTPException(status_code=404, detail="实验数据集不存在或不属于当前 Life")
        try:
            record, content = read_active_experimental_data_file(
                db, _muscle_experimental_data_file_store(),
                dataset_id=dataset_id, file_id=file_id, owner_user_id=owner_user_id,
            )
        except MuscleExperimentalDataFileError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        _record_muscle_experimental_data_access(
            db, entity_id=entity_id, dataset_id=dataset_id,
            actor_user_id=owner_user_id, action="file_downloaded",
            file_id=record.file_id, file_sha256=record.sha256,
            byte_length=record.byte_length,
        )
        db.commit()
        return Response(
            content=content,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="muscle-data-{record.file_id}.bin"',
                "X-Content-Type-Options": "nosniff",
                "ETag": f'"{record.sha256}"',
            },
        )


@app.post(
    "/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/protocols",
    status_code=201,
)
def create_muscle_experiment_protocol(
    entity_id: str,
    dataset_id: str,
    payload: MuscleExperimentProtocolCreateRequest,
):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="实验协议登记必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_user_id:
            raise HTTPException(status_code=404, detail="Life 不存在或不属于当前用户")
        try:
            record = create_experiment_protocol(
                db,
                entity_id=entity_id,
                dataset_id=dataset_id,
                owner_user_id=owner_user_id,
                store=_muscle_experimental_data_file_store(),
                **payload.model_dump(),
            )
            db.commit()
            db.refresh(record)
            return {
                "protocol_id": record.protocol_id,
                "entity_id": record.entity_id,
                "dataset_id": record.dataset_id,
                "pseudonymous_subject_code": record.pseudonymous_subject_code,
                "target_muscle": record.target_muscle,
                "task_type": record.task_type,
                "measurement_kind": record.measurement_kind,
                "device_name": record.device_name,
                "device_configuration": record.device_configuration_json,
                "calibration_file_id": record.calibration_file_id,
                "sampling_rate_hz": record.sampling_rate_hz,
                "posture_description": record.posture_description,
                "joint_angles": record.joint_angles_json,
                "external_load_value": record.external_load_value,
                "external_load_unit": record.external_load_unit,
                "mvc_percent": record.mvc_percent,
                "time_sync_method": record.time_sync_method,
                "units": record.units_json,
                "processing_steps": record.processing_steps_json,
                "missing_data": record.missing_data_json,
                "exclusion_criteria": record.exclusion_criteria,
                "measurement_uncertainty": record.measurement_uncertainty_json,
                "status": record.status,
                "created_at": record.created_at,
            }
        except MuscleExperimentProtocolError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="实验协议登记发生并发或引用冲突") from exc


@app.get("/api/v1/life/{entity_id}/muscle-experimental-datasets/{dataset_id}/protocols")
def list_muscle_experiment_protocols(entity_id: str, dataset_id: str):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="读取实验协议必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_user_id:
            raise HTTPException(status_code=404, detail="Life 不存在或不属于当前用户")
        try:
            records = list_owned_experiment_protocols(
                db, entity_id=entity_id, dataset_id=dataset_id,
                owner_user_id=owner_user_id,
            )
        except MuscleExperimentProtocolError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return [{
            "protocol_id": item.protocol_id,
            "dataset_id": item.dataset_id,
            "pseudonymous_subject_code": item.pseudonymous_subject_code,
            "target_muscle": item.target_muscle,
            "task_type": item.task_type,
            "measurement_kind": item.measurement_kind,
            "device_name": item.device_name,
            "sampling_rate_hz": item.sampling_rate_hz,
            "joint_angles": item.joint_angles_json,
            "external_load_value": item.external_load_value,
            "external_load_unit": item.external_load_unit,
            "mvc_percent": item.mvc_percent,
            "units": item.units_json,
            "processing_steps": item.processing_steps_json,
            "missing_data": item.missing_data_json,
            "measurement_uncertainty": item.measurement_uncertainty_json,
            "status": item.status,
            "created_at": item.created_at,
        } for item in records]


@app.post("/api/v1/life/{entity_id}/muscle-parameter-validations", status_code=201)
def create_muscle_parameter_validation_api(
    entity_id: str,
    payload: MuscleParameterValidationCreateRequest,
):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="参数验证登记必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        try:
            record = create_muscle_parameter_validation(
                db,
                entity_id=entity_id,
                owner_user_id=owner_user_id,
                **payload.model_dump(),
            )
            db.commit()
            db.refresh(record)
            return {
                "validation_id": record.validation_id,
                "entity_id": record.entity_id,
                "dataset_id": record.dataset_id,
                "protocol_id": record.protocol_id,
                "muscle_id": record.muscle_id,
                "parameter_snapshot_sha256": record.parameter_snapshot_sha256,
                "analysis_code_commit": record.analysis_code_commit,
                "dependency_lock_sha256": record.dependency_lock_sha256,
                "status": record.status,
                "scope": record.scope_json,
                "created_at": record.created_at,
                "review_required": True,
                "scientific_validation_confirmed": False,
                "real_world_clearance": False,
            }
        except MuscleParameterValidationError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="参数验证证据登记发生并发或引用冲突") from exc


@app.get("/api/v1/life/{entity_id}/muscle-parameter-validations")
def list_muscle_parameter_validations_api(entity_id: str):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="读取参数验证记录必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        try:
            records = list_owned_muscle_parameter_validations(
                db, entity_id=entity_id, owner_user_id=owner_user_id,
            )
        except MuscleParameterValidationError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return [{
            "validation_id": item.validation_id,
            "dataset_id": item.dataset_id,
            "protocol_id": item.protocol_id,
            "muscle_id": item.muscle_id,
            "parameter_snapshot_sha256": item.parameter_snapshot_sha256,
            "analysis_code_commit": item.analysis_code_commit,
            "dependency_lock_sha256": item.dependency_lock_sha256,
            "status": item.status,
            "scope": item.scope_json,
            "decision_reason": item.decision_reason,
            "created_at": item.created_at,
            "reviewed_at": item.reviewed_at,
        } for item in records]



@app.post("/api/v1/life/{entity_id}/muscle-parameter-validations/{validation_id}/analysis-runs/{run_id}/queue")
def queue_muscle_parameter_analysis_run_api(entity_id: str, validation_id: str, run_id: str):
    """由 Life 所有者复核固定输入后提交任务队列。"""
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="分析任务入队必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        try:
            event = queue_muscle_parameter_analysis_run(db, entity_id=entity_id,
                validation_id=validation_id, run_id=run_id, owner_user_id=owner_user_id,
                store=_muscle_experimental_data_file_store())
            db.commit()
            return {"run_id": run_id, "status": "queued", "event_sequence": event["sequence"],
                    "event_sha256": event["event_sha256"], "automatic_execution": False}
        except MuscleParameterAnalysisRunError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="分析任务入队发生并发冲突") from exc


@app.post(
    "/api/v1/life/{entity_id}/muscle-parameter-validations/{validation_id}/analysis-runs/prepare",
    status_code=201,
)
def prepare_muscle_parameter_analysis_run_api(entity_id: str, validation_id: str):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="分析输入清单准备必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        try:
            run = prepare_muscle_parameter_analysis_run(
                db,
                entity_id=entity_id,
                validation_id=validation_id,
                owner_user_id=owner_user_id,
                store=_muscle_experimental_data_file_store(),
            )
            db.commit()
            db.refresh(run)
            return {
                "run_id": run.run_id,
                "validation_id": run.validation_id,
                "status": run.status,
                "manifest_schema_version": run.manifest_schema_version,
                "input_manifest_sha256": run.input_manifest_sha256,
                "analysis_code_commit": run.analysis_code_commit,
                "dependency_lock_sha256": run.dependency_lock_sha256,
                "execution_started": False,
                "user_code_executed": False,
                "scientific_validation_claim": False,
            }
        except MuscleParameterAnalysisRunError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="分析输入清单登记发生并发冲突") from exc


class AnalysisWorkerLeaseExpiryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_size: int = Field(default=100, ge=1, le=500)


class AnalysisWorkerCredentialProvisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    worker_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    key_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    scopes: list[Literal["analysis_artifact:write", "analysis_task:claim", "analysis_input:read"]] = Field(min_length=1, max_length=3)
    expires_at: datetime | None = None


def _require_analysis_worker_admin(request: Request) -> str:
    raw_keyring = os.getenv("ANALYSIS_WORKER_ADMIN_KEYRING_JSON", "")
    if not raw_keyring:
        raise HTTPException(status_code=503, detail="分析 Worker 独立管理员认证未配置")
    try:
        keyring = parse_analysis_worker_admin_keyring_json(raw_keyring)
    except AnalysisWorkerAdminAuthError as exc:
        raise HTTPException(status_code=503, detail="分析 Worker 独立管理员认证配置无效") from exc
    try:
        return authenticate_analysis_worker_admin_authorization(
            request.headers.get("x-analysis-worker-admin-authorization", ""), keyring
        )
    except AnalysisWorkerAdminAuthError as exc:
        raise HTTPException(
            status_code=401, detail="需要有效的分析 Worker 独立管理员令牌",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


@app.post("/api/v1/muscle-analysis-worker-admin/leases/expire")
def expire_analysis_worker_leases_api(
    payload: AnalysisWorkerLeaseExpiryRequest, request: Request,
):
    """管理员手动触发过期租约终止；不自动重试任务。"""
    _require_analysis_worker_admin(request)
    with SessionLocal() as db:
        try:
            failed = fail_expired_analysis_worker_leases(db, batch_size=payload.batch_size)
            db.commit()
            return {
                "failed_runs": failed,
                "batch_size": payload.batch_size,
                "automatic_retry": False,
            }
        except AnalysisWorkerLeaseError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="过期 Worker 租约处理发生并发冲突") from exc


@app.post("/api/v1/muscle-analysis-worker-admin/credentials", status_code=201)
def provision_analysis_worker_credential_api(
    payload: AnalysisWorkerCredentialProvisionRequest, request: Request,
):
    """仅使用部署密钥环内的密钥登记 Worker；请求体不接受任何明文密钥。"""
    operator_id = _require_analysis_worker_admin(request)
    try:
        deployment_keyring = parse_analysis_worker_keyring(
            os.getenv("ANALYSIS_WORKER_HMAC_KEYRING_JSON", "")
        )
    except AnalysisWorkerAuthError as exc:
        raise HTTPException(status_code=503, detail="分析 Worker HMAC keyring 未正确配置") from exc
    secret = deployment_keyring.get((payload.worker_id, payload.key_id))
    if secret is None:
        raise HTTPException(status_code=409, detail="部署密钥环中不存在指定 Worker 身份与 key_id")
    with SessionLocal() as db:
        try:
            record = register_analysis_worker_credential(
                db, worker_id=payload.worker_id, key_id=payload.key_id,
                secret=secret, actor_id=operator_id, scopes=list(payload.scopes),
                expires_at=payload.expires_at,
            )
            db.commit()
            return {
                "credential_id": record.credential_id,
                "worker_id": record.worker_id,
                "key_id": record.key_id,
                "secret_fingerprint": record.secret_fingerprint,
                "scopes": record.scopes_json,
                "status": record.status,
                "created_by_actor_id": record.created_by_actor_id,
                "expires_at": record.expires_at,
            }
        except AnalysisWorkerAuthError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Worker 凭证登记发生并发冲突") from exc


@app.post("/api/v1/muscle-analysis-worker-admin/credentials/{worker_id}/{key_id}/revoke")
def revoke_analysis_worker_credential_api(worker_id: str, key_id: str, request: Request):
    operator_id = _require_analysis_worker_admin(request)
    with SessionLocal() as db:
        try:
            record = revoke_analysis_worker_credential(
                db, worker_id=worker_id, key_id=key_id, actor_id=operator_id,
            )
            db.commit()
            return {
                "credential_id": record.credential_id,
                "worker_id": record.worker_id,
                "key_id": record.key_id,
                "status": record.status,
                "revoked_at": record.revoked_at,
                "revoked_by_actor_id": record.revoked_by_actor_id,
            }
        except AnalysisWorkerAuthError as exc:
            db.rollback()
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Worker 凭证撤销发生并发冲突") from exc


@app.post("/api/v1/muscle-analysis-worker/tasks/claim")
async def claim_muscle_analysis_worker_task_api(request: Request):
    """Worker 通过 HMAC 领取一个 queued 任务；nonce、租约与事件同事务提交。"""
    headers = _analysis_worker_headers(request)
    raw_body = await request.body()
    payload = _parse_analysis_worker_json(raw_body)
    if not isinstance(payload, dict) or set(payload) - {"lease_duration_seconds"}:
        raise HTTPException(status_code=422, detail="Worker 领取请求字段无效")
    duration = payload.get("lease_duration_seconds", 120)
    if isinstance(duration, bool) or not isinstance(duration, int):
        raise HTTPException(status_code=422, detail="租约时长必须为整数")
    keyring = _analysis_worker_keyring()
    with SessionLocal() as db:
        try:
            credential = _authenticate_analysis_worker(db, request, headers, keyring, raw_body, "analysis_task:claim")
            result = claim_analysis_worker_task(
                db, worker_id=credential.worker_id, key_id=credential.key_id,
                lease_duration_seconds=duration,
            )
            db.commit()
            return {
                "run_id": result["run_id"], "lease_id": result["lease_id"],
                "lease_token": result["lease_token"],
                "expires_at": result["expires_at"].isoformat(),
                "attempt_count": result["attempt_count"],
            }
        except (AnalysisWorkerAuthError, AnalysisWorkerLeaseError) as exc:
            db.rollback()
            raise HTTPException(status_code=409 if isinstance(exc, AnalysisWorkerLeaseError) else 401, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Worker 领取事务发生并发冲突") from exc



@app.post("/api/v1/muscle-analysis-worker/runs/{run_id}/complete")
async def complete_muscle_analysis_worker_task_api(run_id: str, request: Request):
    """完成任务；服务端强制要求 metrics_json 和 validation_report_json。"""
    headers = _analysis_worker_headers(request)
    raw_body = await request.body()
    payload = _parse_analysis_worker_json(raw_body)
    if not isinstance(payload, dict) or set(payload) != {"lease_token"} or not isinstance(payload.get("lease_token"), str):
        raise HTTPException(status_code=422, detail="Worker 完成请求必须且只能包含 lease_token")
    with SessionLocal() as db:
        try:
            credential = _authenticate_analysis_worker(db, request, headers, _analysis_worker_keyring(), raw_body, "analysis_task:claim")
            event = complete_analysis_worker_task(db, run_id=run_id, worker_id=credential.worker_id,
                credential_id=credential.credential_id, lease_token=payload["lease_token"])
            db.commit()
            return {"run_id": run_id, "status": "completed", "event_sequence": event["sequence"],
                    "event_sha256": event["event_sha256"]}
        except AnalysisWorkerAuthError as exc:
            db.rollback()
            raise HTTPException(status_code=401, detail="Worker 身份验证或授权失败") from exc
        except AnalysisWorkerLeaseError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Worker 完成事务发生并发冲突") from exc


@app.post("/api/v1/muscle-analysis-worker/runs/{run_id}/fail")
async def fail_muscle_analysis_worker_task_api(run_id: str, request: Request):
    """由当前有效租约持有者显式标记失败；不会自动重试。"""
    headers = _analysis_worker_headers(request)
    raw_body = await request.body()
    payload = _parse_analysis_worker_json(raw_body)
    if (not isinstance(payload, dict) or set(payload) != {"lease_token", "reason"}
        or not isinstance(payload.get("lease_token"), str) or not isinstance(payload.get("reason"), str)):
        raise HTTPException(status_code=422, detail="Worker 失败请求必须包含 lease_token 与 reason")
    with SessionLocal() as db:
        try:
            credential = _authenticate_analysis_worker(db, request, headers, _analysis_worker_keyring(), raw_body, "analysis_task:claim")
            event = fail_analysis_worker_task(db, run_id=run_id, worker_id=credential.worker_id,
                credential_id=credential.credential_id, lease_token=payload["lease_token"], reason=payload["reason"])
            db.commit()
            return {"run_id": run_id, "status": "failed", "event_sequence": event["sequence"],
                    "event_sha256": event["event_sha256"], "automatic_retry": False}
        except AnalysisWorkerAuthError as exc:
            db.rollback()
            raise HTTPException(status_code=401, detail="Worker 身份验证或授权失败") from exc
        except AnalysisWorkerLeaseError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Worker 失败状态登记发生并发冲突") from exc


@app.post("/api/v1/muscle-analysis-worker/runs/{run_id}/heartbeat")
async def heartbeat_muscle_analysis_worker_lease_api(run_id: str, request: Request):
    """Worker 使用原租约令牌续租；请求体与 HMAC 签名绑定。"""
    headers = _analysis_worker_headers(request)
    raw_body = await request.body()
    payload = _parse_analysis_worker_json(raw_body)
    if (
        not isinstance(payload, dict)
        or set(payload) != {"lease_token", "lease_duration_seconds"}
        or not isinstance(payload.get("lease_token"), str)
        or isinstance(payload.get("lease_duration_seconds"), bool)
        or not isinstance(payload.get("lease_duration_seconds"), int)
    ):
        raise HTTPException(status_code=422, detail="Worker 心跳请求必须包含租约令牌和整数租约时长")
    with SessionLocal() as db:
        try:
            credential = _authenticate_analysis_worker(
                db, request, headers, _analysis_worker_keyring(), raw_body, "analysis_task:claim"
            )
            lease = validate_analysis_worker_lease(
                db, run_id=run_id, worker_id=credential.worker_id,
                credential_id=credential.credential_id, lease_token=payload["lease_token"],
            )
            lease = heartbeat_analysis_worker_lease(
                db, run_id=run_id, worker_id=credential.worker_id,
                lease_token=payload["lease_token"],
                lease_duration_seconds=payload["lease_duration_seconds"],
            )
            db.commit()
            return {"run_id": run_id, "lease_id": lease.lease_id, "expires_at": lease.expires_at.isoformat()}
        except (AnalysisWorkerAuthError, AnalysisWorkerLeaseError) as exc:
            db.rollback()
            raise HTTPException(status_code=409 if isinstance(exc, AnalysisWorkerLeaseError) else 401, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Worker 心跳事务发生并发冲突") from exc


def _analysis_worker_headers(request: Request) -> dict[str, str]:
    names = {
        "worker_id": "x-analysis-worker-id", "key_id": "x-analysis-worker-key-id",
        "timestamp": "x-analysis-worker-timestamp", "nonce": "x-analysis-worker-nonce",
        "signature": "x-analysis-worker-signature",
    }
    headers = {key: request.headers.get(name, "") for key, name in names.items()}
    if any(not value for value in headers.values()):
        raise HTTPException(status_code=401, detail="分析 Worker 身份签名头不完整")
    return headers


def _analysis_worker_keyring():
    try:
        return parse_analysis_worker_keyring(os.getenv("ANALYSIS_WORKER_HMAC_KEYRING_JSON", ""))
    except AnalysisWorkerAuthError as exc:
        raise HTTPException(status_code=503, detail="分析 Worker HMAC keyring 未正确配置") from exc


def _parse_analysis_worker_json(raw_body: bytes):
    if not raw_body or len(raw_body) > 17 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="分析 Worker 请求体为空或超过 17 MiB")
    try:
        return json.loads(
            raw_body.decode("utf-8"),
            object_pairs_hook=lambda pairs: _reject_duplicate_json_keys(pairs),
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"非法 JSON 常量：{value}")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="分析 Worker 请求体必须是无重复键的有效 UTF-8 JSON") from exc


def _authenticate_analysis_worker(db, request, headers, keyring, raw_body, required_scope):
    return authenticate_analysis_worker_request(
        db, keyring=keyring, worker_id=headers["worker_id"], key_id=headers["key_id"],
        method=request.method, canonical_path=request.url.path, body=raw_body,
        timestamp=headers["timestamp"], nonce=headers["nonce"],
        signature=headers["signature"], required_scope=required_scope,
    )


@app.post("/api/v1/muscle-analysis-worker/runs/{run_id}/manifest")
async def read_muscle_analysis_worker_manifest_api(run_id: str, request: Request):
    """读取当前租约任务的固定输入清单；不接受客户端指定 storage_key。"""
    headers = _analysis_worker_headers(request)
    raw_body = await request.body()
    payload = _parse_analysis_worker_json(raw_body)
    if not isinstance(payload, dict) or set(payload) != {"lease_token"} or not isinstance(payload.get("lease_token"), str):
        raise HTTPException(status_code=422, detail="Worker 清单请求必须且只能包含 lease_token")
    with SessionLocal() as db:
        try:
            credential = _authenticate_analysis_worker(db, request, headers, _analysis_worker_keyring(), raw_body, "analysis_input:read")
            result = read_worker_run_manifest(db, run_id=run_id, worker_id=credential.worker_id,
                credential_id=credential.credential_id, lease_token=payload["lease_token"])
            db.commit()
            return result
        except (AnalysisWorkerAuthError, AnalysisWorkerLeaseError, AnalysisWorkerInputError) as exc:
            db.rollback()
            raise HTTPException(status_code=401 if isinstance(exc, AnalysisWorkerAuthError) else 403, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Worker 输入清单读取发生并发冲突") from exc


@app.post("/api/v1/muscle-analysis-worker/runs/{run_id}/inputs/{file_id}")
async def read_muscle_analysis_worker_input_api(run_id: str, file_id: str, request: Request):
    """仅读取固定输入清单明确引用且归属当前运行所有者的文件。"""
    headers = _analysis_worker_headers(request)
    raw_body = await request.body()
    payload = _parse_analysis_worker_json(raw_body)
    if not isinstance(payload, dict) or set(payload) != {"lease_token"} or not isinstance(payload.get("lease_token"), str):
        raise HTTPException(status_code=422, detail="Worker 输入文件请求必须且只能包含 lease_token")
    with SessionLocal() as db:
        try:
            credential = _authenticate_analysis_worker(db, request, headers, _analysis_worker_keyring(), raw_body, "analysis_input:read")
            record, content = read_worker_run_input_file(db, _muscle_experimental_data_file_store(),
                run_id=run_id, file_id=file_id, worker_id=credential.worker_id,
                credential_id=credential.credential_id, lease_token=payload["lease_token"])
            db.commit()
            return Response(content=content, media_type="application/octet-stream", headers={
                "Content-Length": str(len(content)), "X-Input-SHA256": record.sha256,
                "X-Input-File-Role": record.file_role, "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store, max-age=0", "Pragma": "no-cache",
                "Referrer-Policy": "no-referrer"})
        except (AnalysisWorkerAuthError, AnalysisWorkerLeaseError, AnalysisWorkerInputError) as exc:
            db.rollback()
            raise HTTPException(status_code=401 if isinstance(exc, AnalysisWorkerAuthError) else 403, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Worker 输入文件读取发生并发冲突") from exc


@app.post("/api/v1/muscle-analysis-worker/runs/{run_id}/artifacts", status_code=201)
async def upload_muscle_analysis_worker_artifact_api(run_id: str, request: Request):
    """仅接受独立 HMAC Worker 身份；nonce 与产物登记共用一个事务。"""
    header_names = {
        "worker_id": "x-analysis-worker-id",
        "key_id": "x-analysis-worker-key-id",
        "timestamp": "x-analysis-worker-timestamp",
        "nonce": "x-analysis-worker-nonce",
        "signature": "x-analysis-worker-signature",
    }
    headers = {key: request.headers.get(name, "") for key, name in header_names.items()}
    if any(not value for value in headers.values()):
        raise HTTPException(status_code=401, detail="分析 Worker 身份签名头不完整")
    raw_body = await request.body()
    if not raw_body or len(raw_body) > 17 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="分析 Worker 上传请求为空或超过 17 MiB")
    try:
        payload = json.loads(
            raw_body.decode("utf-8"),
            object_pairs_hook=lambda pairs: _reject_duplicate_json_keys(pairs),
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"非法 JSON 常量：{value}")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="分析 Worker 请求体必须是无重复键的有效 UTF-8 JSON") from exc
    allowed_fields = {"artifact_role", "content_base64", "schema_version", "media_type", "metadata", "lease_token"}
    if not isinstance(payload, dict) or set(payload) - allowed_fields:
        raise HTTPException(status_code=422, detail="分析 Worker 请求字段不符合规范")
    if not {"artifact_role", "content_base64", "schema_version", "lease_token"}.issubset(payload):
        raise HTTPException(status_code=422, detail="分析 Worker 请求缺少必要字段")
    if (
        not isinstance(payload["artifact_role"], str)
        or not isinstance(payload["content_base64"], str)
        or not isinstance(payload["schema_version"], str)
        or not isinstance(payload["lease_token"], str)
        or ("media_type" in payload and payload["media_type"] is not None and not isinstance(payload["media_type"], str))
        or ("metadata" in payload and not isinstance(payload["metadata"], dict))
    ):
        raise HTTPException(status_code=422, detail="分析 Worker 产物字段类型无效")
    try:
        content = base64.b64decode(payload["content_base64"].encode("ascii"), validate=True)
    except (UnicodeEncodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="分析 Worker 产物内容必须使用标准 Base64") from exc
    if not content or len(content) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="单个 Worker 产物必须为非空且不超过 12 MiB")
    try:
        keyring = parse_analysis_worker_keyring(
            os.getenv("ANALYSIS_WORKER_HMAC_KEYRING_JSON", "")
        )
    except AnalysisWorkerAuthError as exc:
        raise HTTPException(status_code=503, detail="分析 Worker HMAC keyring 未正确配置") from exc

    with SessionLocal() as db:
        try:
            credential = authenticate_analysis_worker_request(
                db,
                keyring=keyring,
                worker_id=headers["worker_id"],
                key_id=headers["key_id"],
                method=request.method,
                canonical_path=request.url.path,
                body=raw_body,
                timestamp=headers["timestamp"],
                nonce=headers["nonce"],
                signature=headers["signature"],
                required_scope="analysis_artifact:write",
            )
            validate_analysis_worker_lease(
                db, run_id=run_id, worker_id=credential.worker_id,
                credential_id=credential.credential_id, lease_token=payload["lease_token"],
            )
            artifact = register_analysis_run_artifact(
                db,
                _muscle_experimental_data_file_store(),
                run_id=run_id,
                actor_id=credential.worker_id,
                artifact_role=payload["artifact_role"],
                content=content,
                schema_version=payload["schema_version"],
                media_type=payload.get("media_type"),
                metadata=payload.get("metadata"),
            )
            db.commit()
            db.refresh(artifact)
            return {
                "artifact_id": artifact.artifact_id,
                "run_id": artifact.run_id,
                "artifact_role": artifact.artifact_role,
                "sha256": artifact.sha256,
                "byte_length": artifact.byte_length,
                "worker_id": credential.worker_id,
                "registered": True,
            }
        except AnalysisWorkerAuthError as exc:
            db.rollback()
            raise HTTPException(status_code=401, detail="分析 Worker 身份验证或授权失败") from exc
        except AnalysisRunArtifactError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except AnalysisWorkerLeaseError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="分析 Worker 产物登记发生并发冲突") from exc


def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 对象包含重复字段")
        result[key] = value
    return result


@app.get("/api/v1/muscle-parameter-analysis-runs/{run_id}/artifacts")
def list_muscle_parameter_analysis_run_artifacts_api(run_id: str):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="读取分析结果必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        try:
            records = list_owned_analysis_run_artifacts(
                db, run_id=run_id, owner_user_id=owner_user_id,
            )
            return [{
                "artifact_id": item.artifact_id,
                "run_id": item.run_id,
                "artifact_role": item.artifact_role,
                "schema_version": item.schema_version,
                "sha256": item.sha256,
                "byte_length": item.byte_length,
                "media_type": item.media_type,
                "metadata": item.metadata_json,
                "created_at": item.created_at,
            } for item in records]
        except AnalysisRunArtifactError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/v1/muscle-parameter-analysis-artifacts/{artifact_id}/content")
def read_muscle_parameter_analysis_run_artifact_api(artifact_id: str):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="下载分析结果必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        try:
            record, content = read_owned_analysis_run_artifact(
                db, _muscle_experimental_data_file_store(),
                artifact_id=artifact_id, owner_user_id=owner_user_id,
            )
            return Response(
                content=content,
                media_type=record.media_type or "application/octet-stream",
                headers={
                    "Content-Disposition": f'attachment; filename="{record.artifact_id}"',
                    "X-Content-SHA256": record.sha256,
                    "X-Content-Length": str(record.byte_length),
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "private, no-store, max-age=0",
                    "Pragma": "no-cache",
                    "Referrer-Policy": "no-referrer",
                },
            )
        except AnalysisRunArtifactError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/v1/life/{entity_id}/muscle-parameter-validations/{validation_id}/decision")
def decide_muscle_parameter_validation_api(
    entity_id: str,
    validation_id: str,
    payload: MuscleParameterValidationDecisionRequest,
):
    reviewer_user_id = current_user_id.get()
    if not reviewer_user_id:
        raise HTTPException(status_code=401, detail="独立审核必须使用审核员用户会话")
    with SessionLocal() as db:
        try:
            record, event = decide_muscle_parameter_validation(
                db,
                entity_id=entity_id,
                validation_id=validation_id,
                reviewer_user_id=reviewer_user_id,
                decision=payload.decision,
                reason=payload.reason,
                reviewer_attestation=payload.reviewer_attestation,
                store=_muscle_experimental_data_file_store(),
            )
            db.commit()
            db.refresh(record)
            return {
                "validation_id": record.validation_id,
                "status": record.status,
                "reviewer_user_id": record.reviewer_user_id,
                "reviewed_at": record.reviewed_at,
                "decision_reason": record.decision_reason,
                "audit_event_id": event.event_id,
                "evidence_manifest_sha256": event.evidence_manifest_sha256,
                "review_scope": "independent_human_evidence_review_only",
                "scientific_validation_claim": False,
                "clinical_or_real_world_clearance": False,
            }
        except MuscleParameterValidationReviewError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="参数验证审核发生并发或审计写入冲突") from exc


@app.post("/api/v1/life/{entity_id}/muscle-parameter-validations/{validation_id}/revoke")
def revoke_muscle_parameter_validation_api(
    entity_id: str,
    validation_id: str,
    payload: MuscleParameterValidationRevokeRequest,
):
    reviewer_user_id = current_user_id.get()
    if not reviewer_user_id:
        raise HTTPException(status_code=401, detail="验证结果撤销必须使用审核员用户会话")
    with SessionLocal() as db:
        try:
            record, event = revoke_muscle_parameter_validation(
                db,
                entity_id=entity_id,
                validation_id=validation_id,
                reviewer_user_id=reviewer_user_id,
                reason=payload.reason,
            )
            db.commit()
            db.refresh(record)
            return {
                "validation_id": record.validation_id,
                "status": record.status,
                "audit_event_id": event.event_id,
                "evidence_manifest_sha256": event.evidence_manifest_sha256,
                "review_scope": "independent_human_evidence_review_only",
                "scientific_validation_claim": False,
                "clinical_or_real_world_clearance": False,
            }
        except MuscleParameterValidationReviewError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="参数验证撤销发生并发或审计写入冲突") from exc


@app.post(
    "/api/v1/life/{entity_id}/muscle-experimental-datasets",
    status_code=201,
)
def create_muscle_experimental_dataset(
    entity_id: str,
    payload: MuscleExperimentalDatasetCreateRequest,
):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="实验数据集登记必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        life = _get_life(db, entity_id, lock=True)
        if life.owner_user_id != owner_user_id:
            raise HTTPException(status_code=403, detail="实验数据集登记仅允许 Life 所有者执行")
        try:
            record = register_experimental_dataset(
                db,
                entity_id=entity_id,
                owner_user_id=owner_user_id,
                source_title=payload.source_title,
                source_authors=payload.source_authors,
                source_doi=payload.source_doi,
                source_url=payload.source_url,
                source_version=payload.source_version,
                published_at=payload.published_at,
                license_identifier=payload.license_identifier,
                license_url=payload.license_url,
                ethics_statement=payload.ethics_statement,
                consent_statement=payload.consent_statement,
                dataset_scope=payload.dataset_scope,
                target_muscles=payload.target_muscles,
                measurement_modalities=payload.measurement_modalities,
                source_manifest=payload.source_manifest,
            )
            db.commit()
            db.refresh(record)
            return {
                "dataset_id": record.dataset_id,
                "entity_id": record.entity_id,
                "source_title": record.source_title,
                "source_authors": record.source_authors,
                "source_doi": record.source_doi,
                "source_url": record.source_url,
                "source_version": record.source_version,
                "published_at": record.published_at,
                "retrieved_at": record.retrieved_at,
                "license_identifier": record.license_identifier,
                "license_url": record.license_url,
                "license_review_status": record.license_review_status,
                "privacy_review_status": record.privacy_review_status,
                "dataset_scope": record.dataset_scope,
                "target_muscles": record.target_muscles,
                "measurement_modalities": record.measurement_modalities,
                "manifest_sha256": record.manifest_sha256,
                "status": record.status,
                "created_at": record.created_at,
            }
        except MuscleExperimentalDatasetError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="实验数据集登记发生并发冲突") from exc


@app.get("/api/v1/life/{entity_id}/muscle-experimental-datasets")
def list_muscle_experimental_datasets(entity_id: str):
    owner_user_id = current_user_id.get()
    if not owner_user_id:
        raise HTTPException(status_code=401, detail="读取实验数据集必须使用 Life 所有者用户会话")
    with SessionLocal() as db:
        life = _get_life(db, entity_id)
        if life.owner_user_id != owner_user_id:
            raise HTTPException(status_code=403, detail="实验数据集仅允许 Life 所有者读取")
        try:
            records = list_owned_experimental_datasets(
                db, entity_id=entity_id, owner_user_id=owner_user_id,
            )
        except MuscleExperimentalDatasetError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return [{
            "dataset_id": item.dataset_id,
            "entity_id": item.entity_id,
            "source_title": item.source_title,
            "source_authors": item.source_authors,
            "source_doi": item.source_doi,
            "source_url": item.source_url,
            "source_version": item.source_version,
            "published_at": item.published_at,
            "retrieved_at": item.retrieved_at,
            "license_identifier": item.license_identifier,
            "license_url": item.license_url,
            "license_review_status": item.license_review_status,
            "privacy_review_status": item.privacy_review_status,
            "dataset_scope": item.dataset_scope,
            "target_muscles": item.target_muscles,
            "measurement_modalities": item.measurement_modalities,
            "manifest_sha256": item.manifest_sha256,
            "status": item.status,
            "created_at": item.created_at,
        } for item in records]


def _mhr_trusted_asset_store() -> MhrTrustedAssetStore:
    root = os.getenv("MHR_TRUSTED_ASSET_ROOT", "/var/lib/my-digital-life/mhr-trusted-assets")
    return MhrTrustedAssetStore(root)


@app.post("/api/v1/life/{entity_id}/mhr/trusted-assets", status_code=201)
async def upload_mhr_trusted_asset(
    entity_id: str,
    asset_kind: Literal["source_model", "reference_pose", "target_rig", "metadata"] = Form(...),
    file: UploadFile = File(...),
):
    uploader_user_id = current_user_id.get()
    if not uploader_user_id:
        await file.close()
        raise HTTPException(status_code=401, detail="可信 MHR 资产上传必须使用 Life 所有者用户会话")
    content = bytearray()
    try:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            if len(content) + len(chunk) > 100 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="MHR 资产文件超过 100 MiB 限制")
            content.extend(chunk)
    finally:
        await file.close()
    if not content:
        raise HTTPException(status_code=422, detail="MHR 资产文件不能为空")

    with SessionLocal() as db:
        _get_life(db, entity_id, lock=True)
        try:
            record = register_trusted_asset(
                db, _mhr_trusted_asset_store(), entity_id=entity_id,
                uploader_user_id=uploader_user_id, asset_kind=asset_kind,
                content=bytes(content), media_type=file.content_type or "application/octet-stream",
            )
            db.commit()
            db.refresh(record)
            return {
                "asset_id": record.asset_id, "entity_id": record.entity_id,
                "asset_kind": record.asset_kind, "revision": record.revision,
                "sha256": record.sha256, "byte_size": record.byte_size,
                "media_type": record.media_type, "status": record.status,
                "created_at": record.created_at,
            }
        except MhrTrustedAssetError as exc:
            db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/life/{entity_id}/mhr/trusted-assets")
def list_mhr_trusted_assets(entity_id: str):
    if not current_user_id.get():
        raise HTTPException(status_code=401, detail="读取可信 MHR 资产必须使用用户会话")
    with SessionLocal() as db:
        _get_life(db, entity_id)
        records = (
            db.query(MhrTrustedAssetRecord)
            .filter(MhrTrustedAssetRecord.entity_id == entity_id)
            .order_by(MhrTrustedAssetRecord.asset_kind, MhrTrustedAssetRecord.revision.desc())
            .all()
        )
        return [{
            "asset_id": item.asset_id, "asset_kind": item.asset_kind,
            "revision": item.revision, "sha256": item.sha256,
            "byte_size": item.byte_size, "media_type": item.media_type,
            "status": item.status, "created_at": item.created_at,
        } for item in records]


@app.get("/api/v1/life/{entity_id}/mhr/trusted-assets/{asset_id}/content")
def download_mhr_trusted_asset(entity_id: str, asset_id: str):
    if not current_user_id.get():
        raise HTTPException(status_code=401, detail="读取可信 MHR 资产必须使用用户会话")
    with SessionLocal() as db:
        _get_life(db, entity_id)
        record = db.query(MhrTrustedAssetRecord).filter_by(
            asset_id=asset_id, entity_id=entity_id
        ).one_or_none()
        if record is None:
            raise HTTPException(status_code=404, detail="可信 MHR 资产不存在")
        try:
            active_record, content = read_active_trusted_asset(
                db, _mhr_trusted_asset_store(), asset_id=asset_id,
                entity_id=entity_id, asset_kind=record.asset_kind,
            )
        except MhrTrustedAssetError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return Response(
            content=content, media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="mhr-asset-{active_record.asset_id}.bin"',
                "X-Content-Type-Options": "nosniff",
                "ETag": f'"{active_record.sha256}"',
            },
        )
