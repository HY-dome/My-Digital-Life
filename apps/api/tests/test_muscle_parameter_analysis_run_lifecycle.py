"""分析运行生命周期状态机与哈希链测试。"""
import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).parents[1] / "app" / "ai" / "muscle_parameter_analysis_run_lifecycle.py"
spec = importlib.util.spec_from_file_location("muscle_parameter_analysis_run_lifecycle", MODULE_PATH)
module = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(module)


def test_only_forward_lifecycle_transitions_are_allowed():
    assert module.TRANSITIONS["prepared"] == {"queued"}
    assert module.TRANSITIONS["queued"] == {"running", "cancelled", "failed"}
    assert module.TRANSITIONS["running"] == {"completed", "failed", "cancelled"}
    assert module.TRANSITIONS["completed"] == set()
    assert module.TRANSITIONS["failed"] == set()
    assert module.TRANSITIONS["cancelled"] == set()


def test_event_hash_is_deterministic_and_order_independent():
    event = {
        "event_id": "event-1", "run_id": "run-1", "sequence": 1,
        "from_status": "prepared", "to_status": "queued",
        "actor_id": "worker", "reason": "scheduled",
        "previous_event_sha256": module.ZERO_SHA256,
        "created_at": "2027-01-02T00:00:00+00:00",
    }
    expected = module._event_sha256(event)
    assert module._event_sha256(dict(reversed(list(event.items())))) == expected
    assert module._event_sha256({**event, "to_status": "running"}) != expected


def test_terminal_states_have_no_outgoing_transition():
    for status in ("completed", "failed", "cancelled"):
        assert module.TRANSITIONS[status] == set()
