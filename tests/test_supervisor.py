"""Role/worker/assets layer used by the WeChat workbench."""

from pathlib import Path

import pytest

from agentevo import RuleLLM, build_scenario
from agentevo.llm import Message
from agentevo.mock import make_responder, make_search_backend
from agentevo.supervisor import (
    DemoLeadLLM,
    SuperTeam,
    default_teammates,
    role_for,
)


pytestmark = pytest.mark.skipif(
    not Path("/var/run/docker.sock").exists(),
    reason="the unified sandbox requires Docker",
)


def make_team(tmp_path: Path) -> SuperTeam:
    scenario = build_scenario(
        tmp_path / "team",
        clean=True,
        teammates=default_teammates(),
        lead_llm=DemoLeadLLM(),
        llm_factory=lambda name: RuleLLM(make_responder(), name=name),
        sandbox="docker",
        max_members=9,
        with_web_tools=True,
        search=make_search_backend(),
        allow_network=False,
    )
    return SuperTeam(scenario)


def test_fixed_roles_and_blank_workers_have_distinct_context_policies(
    tmp_path: Path,
) -> None:
    team = make_team(tmp_path)
    researcher = team.scenario.agents["researcher"]
    assert "Team role" in researcher.system_note
    assert role_for("researcher").kind == "specialist"

    worker = team.spawn_worker("lead")
    blank = team.scenario.agents[worker]
    assert team.roles[worker].kind == "worker"
    assert blank.room_compact == 600
    assert "Worker" in blank.system_note
    assert team.roles[worker].context_policy != role_for("lead").context_policy
    assert researcher.memory_top_k == 4
    assert blank.memory_top_k == 2
    assert blank.room_compact < researcher.room_compact


def test_demo_lead_group_chat_never_returns_empty_json():
    reply = DemoLeadLLM().complete([
        Message(
            "system",
            "You are lead, replying in group gid. Respond to the latest human "
            "message. This is a read-only discussion alongside task execution.",
        ),
        Message(
            "user",
            '{"group":{"title":"demo","state":"running"},'
            '"messages":[{"sender":"human","text":"status?"}],'
            '"recent_events":[]}',
        ),
    ])
    assert reply.strip() not in {"{}", "null", ""}
    assert "demo" in reply


def test_verified_goal_promotes_shared_skills_and_dm_recalls_them(
    tmp_path: Path,
) -> None:
    team = make_team(tmp_path)
    worker = team.spawn_worker("lead")
    assert worker == "worker_1"

    run = team.scenario.run_goal(
        "Compare three retrieval evaluation metrics and leave evidence.",
        parallel=2,
        max_replans=0,
    )
    assert run.outcome == "success"
    assert all(row["id"].startswith("task_") for row in run.plan["tasks"])
    assert all(
        record.get("registered_artifacts")
        for record in run.tasks.values()
        if record.get("status") == "success"
    )
    created = team.promote_run(run.plan["tasks"][0]["description"], run)
    assert created
    assets = team.asset_view()
    assert assets["totals"]["skills"] >= 3
    assert all(skill["body"] for skill in assets["skills"])
    assert any(
        "Observed successful tool sequence" in skill["body"]
        for skill in assets["skills"]
    )
    assert any("Evidence: episode ep-" in skill["body"] for skill in assets["skills"])

    reply = team.dm_reply(
        "researcher",
        "What verified procedure should I reuse?",
        [],
    )
    assert reply["recalled"]
    assert "共享资产" in reply["text"]
    assert reply["context"]["assets_considered"] >= 1

    second = team.scenario.run_goal(
        "Reuse the verified procedure for a second retrieval evaluation.",
        parallel=2,
        max_replans=0,
    )
    assert second.outcome == "success"
    worker_episodes = team.scenario.memories[worker].episodes()
    researcher_episodes = team.scenario.memories["researcher"].episodes()
    assert any(episode.retrieved_skills for episode in worker_episodes)
    assert any(episode.retrieved_skills for episode in researcher_episodes)

    skill = team.asset_view()["skills"][0]
    before_feedback = skill["use_count"]
    for _ in range(20):
        updated = team.record_asset_feedback(
            "skill", skill["skill_id"], success=False
        )
        if updated["status"] == "deprecated":
            break
    assert updated["use_count"] >= before_feedback + 5
    assert updated["weight"] < 0.4
    assert updated["status"] == "deprecated"
