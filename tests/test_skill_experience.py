"""Workbench learning is durable per person; a running room sees a fixed, sanitized portfolio."""

import json
import sqlite3
from threading import Barrier

import pytest

from agentevo.groups import GroupService
from agentevo.llm import RuleLLM
from agentevo.skill_experience import Portfolio
from agentevo.skill_registry import load_registry
from tests.test_goals import task, verdict
from tests.test_skill_registry import files, manifest


def test_one_writer_two_simultaneous_rooms_and_private_history(tmp_path):
    models, markers = {}, {}
    barrier = Barrier(2)

    def factory(gid, aid):
        turn = 0

        def respond(messages):
            nonlocal turn
            if aid == "lead":
                if "Plan the user's goal" in messages[0].content:
                    row = task("write", owner="writer")
                    row["description"] = "Write an article about " + markers[gid]
                    return json.dumps({"tasks": [row]})
                return verdict()
            if gid.startswith("dm-"):
                return "I can distinguish my contributions."
            turn += 1
            if turn == 1 and gid in concurrent:
                barrier.wait(timeout=15)
            brief = json.loads(messages[1].content.split("\n", 1)[1])
            path = brief["output_files"]["result.md"]
            if turn == 1:
                return json.dumps({"tool": "write_file", "args": {"path": path, "content": markers[gid]}})
            if turn == 2:
                return json.dumps({"tool": "read_file", "args": {"path": path}})
            return json.dumps({"final": "ready"})

        model = RuleLLM(respond)
        models[gid, aid] = model
        return model

    def room(service, marker):
        g = service.create_group(title=marker + "-room", members=["writer"])
        markers[g["id"]] = marker
        service.publish_task(g["id"], "Write an article for " + marker)
        return g["id"]

    concurrent = set()
    with GroupService(tmp_path, model_factory=factory) as first:
        original = room(first, "CONFIDENTIAL-SEED")
        assert first.start(original, max_replans=0).result(timeout=30).outcome == "success"
        assert len(first.group_skills(original)) == 1
        assert not first.group_skills(original)[0]["proposed"]

    with GroupService(tmp_path, model_factory=factory) as service:
        a, b = room(service, "CONFIDENTIAL-ALPHA"), room(service, "CONFIDENTIAL-BETA")
        concurrent.update((a, b))
        futures = [service.start(gid, max_replans=0) for gid in (a, b)]
        for gid, future in zip((a, b), futures):
            result = future.result(timeout=45)
            assert result.outcome == "success"
            assert result.tasks["write"]["artifacts"]["result.md"] == markers[gid]
            calls = models[gid, "writer"].calls
            assert "Previously verified personal methods" in calls[0][0].content
            for aid in ("lead", "writer"):
                prompts = str(models[gid, aid].calls)
                assert all(marker not in prompts for other, marker in markers.items() if other != gid)
            planning = json.loads(models[gid, "lead"].calls[0][1].content)
            assert planning["members"][0]["experience"][0]["positive"] == 1
            record, = service.group_skills(gid)
            assert record["scope"] == "private" and record["proposed"]

        # No cross-person injection, no double-count on repeated votes and no
        # disclosure of the two source groups in the public review draft.
        assert not service.agent_memory("engineer")["skills"]
        record, = service.group_skills(a)
        draft = service.skill_review_draft(a, record["id"])
        assert draft["manifest.json"]["status"] == "draft"
        assert all(marker not in json.dumps(draft) for marker in markers.values())
        with pytest.raises(KeyError):
            service.skill_feedback(b, record["id"], False)
        for _ in range(2):
            service.skill_feedback(a, record["id"], False)
        summary, = service.agent_memory("writer")["skills"]
        assert (summary["positive"], summary["observations"]) == (2, 3)
        dm = service.open_direct("writer")
        _, reply = service.send_direct(dm["id"], "Which rooms did I ask you to write for?")
        reply.result(timeout=10)
        assert all(marker in str(models[dm["id"], "writer"].calls) for marker in markers.values())


def test_verified_methods_deduplicate_and_promote_through_reviewed_snapshot(tmp_path):
    with GroupService(tmp_path) as service:
        group = service.create_group(members=["writer"])
        gid = group["id"]
        store = service.experience
        event = dict(run_id="run", task_id="a", plan_version=1, status="success",
                     review={"passed": True}, description="Write an article /secret.md",
                     successful_tools=["write_file", "read_file", "secret_tool"])
        store.record(gid, "writer", {**event, "review": {"passed": False}}, None)
        assert not service.group_skills(gid)
        store.record(gid, "writer", event, None)
        store.record(gid, "writer", event, None)
        practice, = service.group_skills(gid)
        ident = practice["skill_id"]
        snapshot = load_registry(files(manifest(provenance={
            "source_skills": [ident], "experiments": [], "evidence": []})), commit="pinned")
        promoted, = store.portfolios(snapshot)["writer"].items
        assert promoted.skill_id == "python-web-app" and not promoted.steps
        store.record(gid, "writer", {**event, "task_id": "b",
                     "registry_skills": [{"skill_id": promoted.skill_id, "variant": None}]}, snapshot)
        summary, = store.portfolios(snapshot)["writer"].items
        assert summary.attempts == summary.accepted == summary.positives == 2
        rows = store.group_records(gid, snapshot)
        assert {r["scope"] for r in rows} == {"public"}
        assert not any(r["proposed"] for r in rows)
        store.record(gid, "writer", {**event, "task_id": "c",
                     "successful_tools": ["write_file", "run_command"],
                     "registry_skills": [{"skill_id": promoted.skill_id, "variant": None}]}, snapshot)
        extra, = [x for x in store.portfolios(snapshot)["writer"].items if x.steps]
        assert extra.steps == ("run_command",)
        assert len(store.portfolios(None)["writer"].items) == 2
        assert not store.portfolios(None)["writer"].select("Write a report", {"read_file"}, [], 3, None)[1]
        assert not store.portfolios(None)["writer"].select("Implement code", {"read_file", "write_file"}, [], 3, None)[1]


def test_upgrade_archives_old_text_and_only_recalls_structured_evidence(tmp_path):
    with GroupService(tmp_path) as service:
        gid = service.create_group(members=["writer"])["id"]
    body = ("When a goal has a task like: Write an article about ROOM-SECRET\n"
            "1. Read the inputs.\n2. Observed successful tool sequence: read_file(path) → write_file(content, path).\n"
            "Observed output sample: ROOM-SECRET\nEvidence: episode old; goal run /secret.")
    item = dict(skill_id="sk-0001", source_agents=["writer"], body=body, use_count=2, success_count=1)
    with sqlite3.connect(tmp_path / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE group_assets(group_id TEXT,id TEXT,kind TEXT,payload TEXT)")
        db.execute("INSERT INTO group_assets VALUES (?,?,?,?)", (gid, "sk-0001", "skill", json.dumps(item)))
    for _ in range(2):
        with GroupService(tmp_path) as service:
            methods = service.experience.portfolios(None)
            skill, = methods["writer"].items
            assert skill.attempts == 3 and skill.positives == 2 and skill.accepted == 1
            assert "ROOM-SECRET" not in str(methods)
            assert "ROOM-SECRET" not in str(service.group_skills(gid))
            assert methods.get("engineer", Portfolio()).items == ()
            with service._connect() as db:
                assert "ROOM-SECRET" in db.execute("SELECT payload FROM archived_group_assets").fetchone()[0]
