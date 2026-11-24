from types import SimpleNamespace

from agentevo.llm import ScriptedLLM
from harness.run_mid_test import (
    DEFAULT_MAX_TASKS,
    ScenarioSpec,
    clarification_for,
    load_skill_snapshot,
    run_scenario,
)
from agentevo.skill_registry import load_registry
from tests.test_skill_registry import variant_files


def test_mid_test_uses_a_small_task_closure():
    assert DEFAULT_MAX_TASKS == 3


def test_dashboard_clarification_uses_existing_room_system_assumptions():
    answer = clarification_for(
        "Extend the meeting room booking system with an interactive dashboard "
        "for a selected date range."
    )
    assert "same booking rules and records" in answer
    assert "dashboard" in answer
    assert "build a simple local browser-accessible" not in answer


def test_mid_test_scenario_pins_the_requested_skill_snapshot(tmp_path, monkeypatch):
    snapshot = load_registry(variant_files(), commit="mid-test-skill-sha")
    seen = {}

    class FakeScenario:
        def __init__(self):
            self.agents = {"dev": SimpleNamespace(system_note="")}

        def run_goal(self, goal, **kwargs):
            return SimpleNamespace(
                outcome="success",
                directory=str(tmp_path / "goal"),
                review={"passed": True},
                tasks={},
                plan={"tasks": []},
            )

        def close(self):
            seen["closed"] = True

    def fake_build_scenario(base, **kwargs):
        seen["snapshot"] = kwargs.get("skill_snapshot")
        return FakeScenario()

    monkeypatch.setattr("harness.run_mid_test.build_scenario", fake_build_scenario)
    spec = ScenarioSpec(
        name="scenario",
        roles={"lead": "Lead prompt", "dev": "Dev prompt"},
        tasks=("Build a local Python web app",),
    )

    result = run_scenario(
        spec,
        tmp_path / "scenario",
        max_steps=5,
        max_tasks=3,
        parallel=1,
        max_replans=0,
        review_context_chars=10_000,
        task_index=1,
        skill_snapshot=snapshot,
        llm_factory=lambda role: ScriptedLLM([]),
    )

    assert seen["snapshot"] is snapshot
    assert seen["closed"] is True
    assert result["runs"][0]["outcome"] == "success"


def test_mid_test_forwards_host_research_backends(tmp_path, monkeypatch):
    seen = {}
    search = object()
    fetch = object()

    class FakeScenario:
        agents = {}

        def run_goal(self, goal, **kwargs):
            return SimpleNamespace(
                outcome="success",
                directory=str(tmp_path / "goal"),
                review={"passed": True},
                tasks={},
                plan={"tasks": []},
            )

        def close(self):
            return None

    def fake_build_scenario(base, **kwargs):
        seen.update(kwargs)
        return FakeScenario()

    monkeypatch.setattr("harness.run_mid_test.build_scenario", fake_build_scenario)
    spec = ScenarioSpec(
        name="scenario",
        roles={"lead": "Lead prompt", "dev": "Dev prompt"},
        tasks=("Research the web",),
    )
    run_scenario(
        spec,
        tmp_path / "scenario",
        max_steps=2,
        max_tasks=1,
        parallel=1,
        max_replans=0,
        review_context_chars=10_000,
        task_index=1,
        llm_factory=lambda role: ScriptedLLM([]),
        search=search,
        fetch=fetch,
    )
    assert seen["search"] is search
    assert seen["fetch"] is fetch
    assert seen["allow_network"] is True
    assert seen["with_web_tools"] is True


def test_load_skill_snapshot_accepts_an_experiment_directory(tmp_path):
    rows = variant_files()
    for relative, text in rows.items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    snapshot = load_skill_snapshot(tmp_path)

    assert snapshot.commit == f"experiment:{tmp_path.name}"
    assert snapshot.source == "experiment"
    assert [skill.id for skill in snapshot.skills] == ["python-web-app"]
