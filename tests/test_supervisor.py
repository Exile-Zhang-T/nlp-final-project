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


def test_demo_preserves_local_episodes_without_creating_group_playbooks(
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
    assert team.scenario.memories[worker].episodes()
    assert not team.scenario.shared_memory.skills()
    reply = team.dm_reply("researcher", "What have you learned?", [])
    assert reply["text"].strip()
