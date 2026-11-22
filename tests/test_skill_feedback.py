import json
from pathlib import Path

import pytest

from agentevo.skill_registry import SkillFeedbackStore


def test_canonical_feedback_records_commit_and_variant(tmp_path):
    path = tmp_path / "skills-feedback.jsonl"
    store = SkillFeedbackStore(path)
    row = store.record(
        "python-web-app",
        variant="hkgai-native",
        registry_commit="abc",
        task_family="goal_task",
        task_id="task_001",
        used=True,
        success=False,
        failure_class="verification_failed",
    )
    assert row["registry_commit"] == "abc"
    assert row["variant"] == "hkgai-native"
    persisted = json.loads(path.read_text(encoding="utf-8"))
    assert persisted["used"] is True
    assert persisted["success"] is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {
            "registry_commit": "",
            "task_family": "f",
            "task_id": "t",
            "used": True,
            "success": True,
        },
        {
            "registry_commit": "abc",
            "task_family": "",
            "task_id": "t",
            "used": True,
            "success": True,
        },
        {
            "registry_commit": "abc",
            "task_family": "f",
            "task_id": "t",
            "used": 1,
            "success": True,
        },
    ],
)
def test_feedback_validation(tmp_path: Path, kwargs):
    with pytest.raises(ValueError):
        SkillFeedbackStore(tmp_path / "feedback.jsonl").record(
            "python-web-app", variant=None, **kwargs
        )
