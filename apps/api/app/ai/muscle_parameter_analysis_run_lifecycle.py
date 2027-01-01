"""肌肉参数分析运行的追加式生命周期事件账本。

本模块只管理状态流转与审计，不启动、不模拟，也不声称隔离执行用户代码。
实际执行必须由后续独立沙箱工作节点承担。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session


ZERO_SHA256 = "0" * 64
TRANSITIONS = {
    "prepared": {"queued"},
    "queued": {"running", "cancelled", "failed"},
    "running": {"completed", "failed", "cancelled"},
    "completed": set(),
    "failed": set(),
    "cancelled": set(),
}


class AnalysisRunLifecycleError(ValueError):
    """分析运行生命周期操作无效。"""


def _timestamp_text(value: datetime) -> str:
    """SQLite 会移除时区信息；统一以 UTC +00:00 形式参与摘要。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _canonical_event(event: dict) -> bytes:
    return json.dumps(
        event, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def _event_sha256(event: dict) -> str:
    return hashlib.sha256(_canonical_event(event)).hexdigest()


def append_analysis_run_event(
    db: Session,
    *,
    run_id: str,
    actor_id: str,
    to_status: str,
    reason: str = "",
    now: datetime | None = None,
) -> dict:
    """锁定运行记录并追加单个合法状态事件；调用方负责提交事务。"""
    if not isinstance(run_id, str) or not run_id or len(run_id) > 36:
        raise AnalysisRunLifecycleError("分析运行标识无效")
    if not isinstance(actor_id, str) or not actor_id.strip() or len(actor_id) > 128:
        raise AnalysisRunLifecycleError("操作者标识无效")
    if not isinstance(reason, str) or len(reason) > 512:
        raise AnalysisRunLifecycleError("状态变更原因不得超过 512 个字符")
    if to_status not in TRANSITIONS:
        raise AnalysisRunLifecycleError("未知的分析运行目标状态")

    run = db.execute(
        text("SELECT run_id FROM muscle_parameter_analysis_runs WHERE run_id = :run_id FOR UPDATE"),
        {"run_id": run_id},
    ).first()
    if run is None:
        raise AnalysisRunLifecycleError("分析运行记录不存在")

    latest = db.execute(
        text("""
            SELECT sequence, to_status, event_sha256
            FROM muscle_parameter_analysis_run_events
            WHERE run_id = :run_id
            ORDER BY sequence DESC LIMIT 1
        """),
        {"run_id": run_id},
    ).first()
    if latest is None:
        sequence, from_status, previous_sha256 = 1, "prepared", ZERO_SHA256
    else:
        sequence = int(latest.sequence) + 1
        from_status = latest.to_status
        previous_sha256 = latest.event_sha256

    if to_status not in TRANSITIONS[from_status]:
        raise AnalysisRunLifecycleError(
            f"不允许分析运行状态从 {from_status} 转换为 {to_status}"
        )

    created_at = now or datetime.now(timezone.utc)
    event = {
        "event_id": str(uuid4()),
        "run_id": run_id,
        "sequence": sequence,
        "from_status": from_status,
        "to_status": to_status,
        "actor_id": actor_id.strip(),
        "reason": reason,
        "previous_event_sha256": previous_sha256,
        "created_at": _timestamp_text(created_at),
    }
    digest = _event_sha256(event)
    db.execute(
        text("""
            INSERT INTO muscle_parameter_analysis_run_events
            (event_id, run_id, sequence, from_status, to_status, actor_id,
             reason, previous_event_sha256, event_sha256, created_at)
            VALUES
            (:event_id, :run_id, :sequence, :from_status, :to_status, :actor_id,
             :reason, :previous_event_sha256, :event_sha256, :created_at)
        """),
        {**event, "event_sha256": digest, "created_at": created_at},
    )
    return {**event, "event_sha256": digest}


def read_analysis_run_event_chain(db: Session, *, run_id: str) -> list[dict]:
    """读取并验证完整哈希链；发现缺序、断链或内容损坏时失败关闭。"""
    rows = db.execute(
        text("""
            SELECT event_id, run_id, sequence, from_status, to_status, actor_id,
                   reason, previous_event_sha256, event_sha256, created_at
            FROM muscle_parameter_analysis_run_events
            WHERE run_id = :run_id ORDER BY sequence
        """),
        {"run_id": run_id},
    ).mappings().all()
    expected_sequence = 1
    previous_sha256 = ZERO_SHA256
    previous_status = "prepared"
    result = []
    for row in rows:
        event = dict(row)
        created_at = event["created_at"]
        event["created_at"] = (
            _timestamp_text(created_at)
            if isinstance(created_at, datetime)
            else str(created_at)
        )
        if (
            event["sequence"] != expected_sequence
            or event["from_status"] != previous_status
            or event["previous_event_sha256"] != previous_sha256
            or event["to_status"] not in TRANSITIONS.get(previous_status, set())
        ):
            raise AnalysisRunLifecycleError("分析运行生命周期事件链结构校验失败")
        digest = _event_sha256(event)
        if digest != event["event_sha256"]:
            raise AnalysisRunLifecycleError("分析运行生命周期事件摘要校验失败")
        result.append(event)
        previous_sha256 = digest
        previous_status = event["to_status"]
        expected_sequence += 1
    return result
