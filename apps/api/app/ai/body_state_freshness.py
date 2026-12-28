"""身体状态时间戳与新鲜度的统一、失败关闭校验。"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

MAX_TTL_SECONDS = 7 * 24 * 60 * 60
DEFAULT_BODY_STATE_TTLS_SECONDS = {
    "muscle": 2.0,
    "joint": 2.0,
    "rigid_body": 2.0,
    "balance": 2.0,
    "skeleton_pose": 5.0,
}
DEFAULT_MAX_FUTURE_SKEW_SECONDS = 5.0


def _finite_positive(value: Any, *, maximum: float = MAX_TTL_SECONDS) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        numeric = float(value)
        return math.isfinite(numeric) and 0.0 < numeric <= maximum
    except (OverflowError, TypeError, ValueError):
        return False


def normalize_utc_datetime(value: Any) -> datetime | None:
    """将 datetime / ISO-8601 字符串统一为 UTC；无法解析时返回 None。"""
    parsed = value
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if not isinstance(parsed, datetime):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        return parsed.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return None


def assess_body_state_freshness(
    observed_at: Any,
    *,
    ttl_seconds: Any,
    now: datetime | None = None,
    max_future_skew_seconds: Any = DEFAULT_MAX_FUTURE_SKEW_SECONDS,
    source: str | None = None,
    revision: Any = None,
) -> dict[str, Any]:
    """评估观测是否可作为当前状态；未来时间、缺失时间和无效策略均失败关闭。"""
    if not _finite_positive(ttl_seconds):
        try:
            ttl_display = (
                float(ttl_seconds)
                if isinstance(ttl_seconds, (int, float)) and not isinstance(ttl_seconds, bool)
                else None
            )
            if ttl_display is not None and not math.isfinite(ttl_display):
                ttl_display = None
        except (OverflowError, TypeError, ValueError):
            ttl_display = None
        return {
            "status": "invalid_policy",
            "fresh": False,
            "reason": "invalid_ttl_seconds",
            "age_seconds": None,
            "ttl_seconds": ttl_display,
            "observed_at": None,
            "source": source,
            "revision": revision,
        }
    try:
        future_skew = float(max_future_skew_seconds)
    except (OverflowError, TypeError, ValueError):
        future_skew = float("nan")
    if (
        isinstance(max_future_skew_seconds, bool)
        or not isinstance(max_future_skew_seconds, (int, float))
        or not math.isfinite(future_skew)
        or future_skew < 0
        or future_skew > 300
    ):
        return {
            "status": "invalid_policy",
            "fresh": False,
            "reason": "invalid_future_skew_tolerance",
            "age_seconds": None,
            "ttl_seconds": float(ttl_seconds),
            "observed_at": None,
            "source": source,
            "revision": revision,
        }

    observed = normalize_utc_datetime(observed_at)
    if observed is None:
        return {
            "status": "unavailable",
            "fresh": False,
            "reason": "missing_or_invalid_observed_at",
            "age_seconds": None,
            "ttl_seconds": float(ttl_seconds),
            "observed_at": None,
            "source": source,
            "revision": revision,
        }
    current = normalize_utc_datetime(now or datetime.now(timezone.utc))
    if current is None:
        current = datetime.now(timezone.utc)
    age = (current - observed).total_seconds()
    if age < -float(max_future_skew_seconds):
        status, reason, fresh = "stale", "future_timestamp_exceeds_tolerance", False
    elif age > float(ttl_seconds):
        status, reason, fresh = "stale", "observation_ttl_expired", False
    elif age < 0:
        status, reason, fresh = "fresh", "within_future_clock_skew_tolerance", True
    else:
        status, reason, fresh = "fresh", "within_ttl", True
    return {
        "status": status,
        "fresh": fresh,
        "reason": reason,
        "age_seconds": round(age, 6),
        "future_skew_seconds": round(max(0.0, -age), 6),
        "ttl_seconds": float(ttl_seconds),
        "observed_at": observed.isoformat(),
        "source": source,
        "revision": revision,
        "future_skew_tolerance_seconds": float(max_future_skew_seconds),
        "time_basis": "server_utc",
    }


def build_body_state_freshness_report(
    observations: dict[str, dict[str, Any]],
    *,
    now: datetime | None = None,
    ttl_overrides: dict[str, Any] | None = None,
    max_future_skew_seconds: Any = DEFAULT_MAX_FUTURE_SKEW_SECONDS,
) -> dict[str, Any]:
    """为五类身体状态生成统一报告；未知类型或无效 TTL 不会被默认为新鲜。"""
    if not isinstance(observations, dict):
        observations = {}
    overrides = ttl_overrides if isinstance(ttl_overrides, dict) else {}
    states: dict[str, Any] = {}
    for state_name, default_ttl in DEFAULT_BODY_STATE_TTLS_SECONDS.items():
        item = observations.get(state_name)
        item = item if isinstance(item, dict) else {}
        ttl = overrides.get(state_name, default_ttl)
        observed_at = normalize_utc_datetime(item.get("observed_at"))
        recorded_at = normalize_utc_datetime(item.get("recorded_at"))
        freshness_timestamp = observed_at or recorded_at
        state_report = assess_body_state_freshness(
            freshness_timestamp,
            ttl_seconds=ttl,
            now=now,
            max_future_skew_seconds=max_future_skew_seconds,
            source=item.get("source"),
            revision=item.get("revision"),
        )
        state_report["observed_at"] = observed_at.isoformat() if observed_at else None
        state_report["recorded_at"] = recorded_at.isoformat() if recorded_at else None
        state_report["freshness_timestamp"] = (
            freshness_timestamp.isoformat() if freshness_timestamp else None
        )
        state_report["time_basis"] = (
            "sensor_observed" if observed_at is not None
            else "server_recorded" if recorded_at is not None
            else "unavailable"
        )
        states[state_name] = state_report
    available_states = [
        item for item in states.values()
        if item["status"] != "unavailable"
    ]
    sensor_observed_states = [
        item for item in available_states if item["time_basis"] == "sensor_observed"
    ]
    server_recorded_states = [
        item for item in available_states if item["time_basis"] == "server_recorded"
    ]
    unknown = sorted(set(observations) - set(DEFAULT_BODY_STATE_TTLS_SECONDS))
    return {
        "schema": "digital-life.body-state-freshness.v1",
        "time_basis": "per_state",
        "states": states,
        "unknown_state_types": unknown,
        "available_state_count": len(available_states),
        "observed_state_count": len(sensor_observed_states),
        "recorded_state_count": len(server_recorded_states),
        "all_available_states_fresh": bool(available_states) and all(
            item["fresh"] for item in available_states
        ),
        "all_observed_states_fresh": bool(sensor_observed_states) and all(
            item["fresh"] for item in sensor_observed_states
        ),
        "strict_ttl_policy": True,
    }
