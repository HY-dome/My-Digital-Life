from datetime import datetime, timedelta, timezone

import pytest

from app.ai.body_state_freshness import (
    DEFAULT_BODY_STATE_TTLS_SECONDS,
    assess_body_state_freshness,
    build_body_state_freshness_report,
    normalize_utc_datetime,
)


def test_naive_datetime_is_normalized_as_utc():
    value = datetime(2026, 12, 29, 12, 0, 0)
    assert normalize_utc_datetime(value).tzinfo == timezone.utc


def test_freshness_accepts_observation_inside_ttl():
    now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
    report = assess_body_state_freshness(
        now - timedelta(seconds=1), ttl_seconds=2, now=now, revision=7,
    )
    assert report["status"] == "fresh"
    assert report["fresh"] is True
    assert report["age_seconds"] == 1
    assert report["revision"] == 7


def test_future_timestamp_beyond_tolerance_is_rejected():
    now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    report = assess_body_state_freshness(
        now + timedelta(seconds=6), ttl_seconds=10, now=now,
    )
    assert report["status"] == "stale"
    assert report["reason"] == "future_timestamp_exceeds_tolerance"
    assert report["fresh"] is False


def test_small_future_skew_is_fresh_but_preserves_negative_age():
    now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    report = assess_body_state_freshness(
        now + timedelta(seconds=2), ttl_seconds=10, now=now,
    )
    assert report["status"] == "fresh"
    assert report["reason"] == "within_future_clock_skew_tolerance"
    assert report["age_seconds"] == -2
    assert report["future_skew_seconds"] == 2


def test_expired_observation_is_stale():
    now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
    report = assess_body_state_freshness(
        now - timedelta(seconds=3), ttl_seconds=2, now=now,
    )
    assert report["reason"] == "observation_ttl_expired"
    assert report["fresh"] is False


@pytest.mark.parametrize(
    ("ttl", "diagnostic_value"),
    [
        (0, 0.0), (-1, -1.0), (True, None), (False, None),
        (float("nan"), None), (float("inf"), None), ("2", None),
        (604801, 604801.0),
    ],
)
def test_invalid_ttl_fails_closed(ttl, diagnostic_value):
    report = assess_body_state_freshness(
        datetime.now(timezone.utc), ttl_seconds=ttl,
    )
    assert report["status"] == "invalid_policy"
    assert report["fresh"] is False
    assert report["ttl_seconds"] == diagnostic_value


@pytest.mark.parametrize("timestamp", [None, "not-a-date", 123, float("nan")])
def test_missing_or_invalid_timestamp_is_unavailable(timestamp):
    report = assess_body_state_freshness(timestamp, ttl_seconds=1)
    assert report["status"] == "unavailable"
    assert report["fresh"] is False


def test_ttl_override_for_every_supported_state_is_reported():
    now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
    observations = {
        name: {"observed_at": now, "source": "unit-test", "revision": 3}
        for name in DEFAULT_BODY_STATE_TTLS_SECONDS
    }
    report = build_body_state_freshness_report(
        observations, now=now, ttl_overrides={"skeleton_pose": 1.5},
    )
    assert report["schema"] == "digital-life.body-state-freshness.v1"
    assert set(report["states"]) == set(DEFAULT_BODY_STATE_TTLS_SECONDS)
    assert report["states"]["skeleton_pose"]["ttl_seconds"] == 1.5
    assert report["all_observed_states_fresh"] is True


def test_invalid_ttl_override_does_not_fall_back_to_default():
    now = datetime.now(timezone.utc)
    report = build_body_state_freshness_report(
        {"balance": {"observed_at": now}},
        ttl_overrides={"balance": float("nan")},
    )
    assert report["states"]["balance"]["status"] == "invalid_policy"
    assert report["states"]["balance"]["fresh"] is False


def test_report_with_no_observations_is_not_reported_as_fresh():
    report = build_body_state_freshness_report({})
    assert report["observed_state_count"] == 0
    assert report["all_observed_states_fresh"] is False


def test_future_skew_tolerance_overflow_fails_closed():
    report = assess_body_state_freshness(
        datetime.now(timezone.utc), ttl_seconds=1, max_future_skew_seconds=10 ** 400,
    )
    assert report["status"] == "invalid_policy"
    assert report["fresh"] is False


def test_recorded_at_is_distinguished_from_sensor_observed_at():
    now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
    recorded = now - timedelta(seconds=2)
    report = build_body_state_freshness_report(
        {"skeleton_pose": {"recorded_at": recorded, "source": "persisted_sandbox_pose", "revision": 4}},
        now=now,
    )
    state = report["states"]["skeleton_pose"]
    assert state["fresh"] is True
    assert state["time_basis"] == "server_recorded"
    assert state["observed_at"] is None
    assert state["recorded_at"] == recorded.isoformat()
    assert state["freshness_timestamp"] == recorded.isoformat()


def test_sensor_observation_timestamp_takes_precedence_over_recorded_at():
    now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
    report = build_body_state_freshness_report(
        {"balance": {
            "observed_at": now - timedelta(seconds=30),
            "recorded_at": now,
            "source": "camera-derived-balance",
        }},
        now=now,
        ttl_overrides={"balance": 5},
    )
    state = report["states"]["balance"]
    assert state["fresh"] is False
    assert state["time_basis"] == "sensor_observed"
    assert state["recorded_at"] == now.isoformat()


def test_server_recorded_states_are_not_counted_as_sensor_observations():
    now = datetime(2026, 12, 29, 12, 0, 10, tzinfo=timezone.utc)
    report = build_body_state_freshness_report(
        {"skeleton_pose": {"recorded_at": now, "source": "sandbox", "revision": 1}},
        now=now,
    )
    assert report["available_state_count"] == 1
    assert report["observed_state_count"] == 0
    assert report["recorded_state_count"] == 1
    assert report["all_available_states_fresh"] is True
    assert report["all_observed_states_fresh"] is False
