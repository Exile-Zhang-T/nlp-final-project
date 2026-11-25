"""Command-line defaults for the persistent workbench."""

from pathlib import Path

from agentevo.groups import GroupService
from agentevo.llm import ScriptedLLM
from harness.run_groups import (
    make_skill_sync,
    parse_args,
    prepare_mid_test_group,
)


def test_workbench_skill_sync_is_opt_in(monkeypatch) -> None:
    assert make_skill_sync(parse_args(["--demo"])) is None
    assert make_skill_sync(parse_args(["--no-skill-sync"])) is None

    seen = {}

    class Manager:
        def __init__(self, *args, **kwargs):
            seen["args"] = args
            seen["kwargs"] = kwargs

        def sync(self, *, force):
            seen["force"] = force

    monkeypatch.setattr("harness.run_groups.SkillSyncManager", Manager)
    manager = make_skill_sync(parse_args(["--skills"]))
    assert isinstance(manager, Manager)
    assert seen["kwargs"]["remote"] == "origin"
    assert seen["kwargs"]["branch"] == "main"
    assert seen["force"] is True


def test_mid_test_page_flag_uses_canvas_roles_and_task(tmp_path) -> None:
    args = parse_args(["--demo", "--mid-test-scenario", "1"])
    assert args.mid_test_scenario == 1
    assert args.mid_test_task == 1

    with GroupService(
        tmp_path,
        model_factory=lambda *_: ScriptedLLM([]),
    ) as service:
        group = prepare_mid_test_group(
            service,
            1,
            1,
            Path(__file__).resolve().parents[1] / "test_sets" / "Mid_Test",
        )

    assert group["title"] == "Mid_Test 1 · Task 1"
    assert [member["id"] for member in group["members"]] == [
        "dev",
        "qa",
        "release",
    ]
    assert "double bookings" in group["goal"]

