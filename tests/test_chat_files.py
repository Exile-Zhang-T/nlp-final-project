import base64
import json
import threading
from types import SimpleNamespace

import pytest

from agentevo.groups import GroupService
from agentevo.llm import Message
from agentevo.scenario import Scenario
from agentevo.web import dispatch


def decision(action, text, recipients=(), offset=0):
    return json.dumps(dict(action=action, text=text, recipients=list(recipients), offset=offset))


def test_group_attachment_dispatch_and_live_worker_read(tmp_path, monkeypatch):
    forwarded = threading.Event()
    running = threading.Event()
    worker_turn = threading.Event()
    prompts = []

    class Model:
        def __init__(self, aid):
            self.aid = aid

        def complete_structured(self, messages, schema):
            if self.aid == "lead":
                page = json.loads(messages[2].content)
                if page["offset"] == 0:
                    return decision("read", "inspect final requirements", offset=8192)
                assert page["body"] == "fixture"
                return decision("reference", "Use the fixture for verification", ["engineer"])
            assert self.aid == "engineer"
            forwarded.set()
            return decision("reply", "I will check the fixture")

        def complete(self, messages):
            prompts.extend(m.content for m in messages)
            return "ok"

    def run(scenario, goal, **kwargs):
        agent = scenario.agents["engineer"]
        running.set()
        assert worker_turn.wait(5)
        agent.llm.complete([Message("user", "next step")])
        return SimpleNamespace(outcome="success", directory=str(scenario.base_dir))

    monkeypatch.setattr(Scenario, "run_goal", run)
    with GroupService(tmp_path, model_factory=lambda _, aid: Model(aid)) as service:
        gid = service.create_group(members=["engineer", "writer"])["id"]
        service.publish_task(gid, "build")
        task = service.start(gid)
        assert running.wait(5)
        file = {"name": "notes.txt", "content": "x" * 8192 + "fixture"}
        human, reply = service.send_group(gid, "test inputs", file=file)
        mention = reply.result(5)
        assert forwarded.wait(5)
        worker_turn.set()
        task.result(5)
        assert mention["file"]["id"] == human["file"]["id"]
        assert mention["target"] == "engineer"
        assert mention["source_message"] == human["sequence"]
        assert any("notes.txt" in p and "read_human_message" in p for p in prompts)
        assert all(file["content"] not in p for p in prompts)
        assert not service._model_messages(gid, "writer", 0)
        assert service.read_human_message(gid, "writer", human["sequence"], 8192)["text"] == "fixture"


def test_mentions_and_private_file_boundaries(tmp_path):
    responders = []

    class Model:
        def __init__(self, scope, aid):
            self.identity = (scope, aid)

        def complete_structured(self, messages, schema):
            responders.append(self.identity)
            assert json.loads(messages[2].content)["body"] == "sample text"
            return decision("reply", "This file does not help this task.")

    with GroupService(tmp_path, model_factory=Model) as service:
        gid = service.create_group(members=["writer", "engineer"])["id"]
        other = service.create_group(members=["writer"])["id"]
        dm = service.open_direct("writer")["id"]
        file = {"name": "sample.txt", "content": "sample text"}
        public, f = service.send_group(gid, mention="writer", file=file)
        f.result(5)
        _, f = service.send_direct(dm, file=file)
        f.result(5)
        private = service.direct_messages(dm)[0]["file"]
        assert responders == [(gid, "writer"), (dm, "writer")]
        assert service.messages(gid)[0]["file"] == public["file"]
        assert not service._model_messages(gid, "engineer", 0)
        assert "sample.txt" in service._model_messages(gid, "writer", 0)[0]["text"]
        assert base64.b64decode(dispatch(service, {"action":"read_file", "args":{
            "gid":dm, "fid":private["id"]}})["data"]) == b"sample text"
        for scope in [gid, other, service.open_direct("engineer")["id"]]:
            with pytest.raises(KeyError):
                service.read_file(scope, private["id"])
        assert private["id"] not in json.dumps(service.messages(gid))


def test_start_waits_for_lead_to_read_task_brief(tmp_path, monkeypatch):
    allow_reply = threading.Event()
    goals = []

    class Lead:
        def complete_structured(self, messages, schema):
            assert allow_reply.wait(5)
            return decision("task", "Deliver the frequency report")

    def run(scenario, goal, **kwargs):
        goals.append(goal)
        return SimpleNamespace(outcome="success", directory=str(scenario.base_dir))

    monkeypatch.setattr(Scenario, "run_goal", run)
    with GroupService(tmp_path, model_factory=lambda *_: Lead()) as service:
        gid = service.create_group(members=["writer"])["id"]
        msg, reply = service.send_group(gid, file={"name":"brief.md", "content":"Count the words"})
        task = service.start(gid)
        allow_reply.set()
        assert reply.result(5)["kind"] == "task_brief"
        task.result(5)
        assert "Deliver the frequency report" in goals[0]

def test_late_attachment_review_preserves_newer_task_across_restart(tmp_path):
    release = threading.Event()

    class Lead:
        def complete_structured(self, messages, schema):
            assert release.wait(5)
            return decision("task", "Earlier request")

    with GroupService(tmp_path, model_factory=lambda *_: Lead()) as service:
        gid = service.create_group()["id"]
        _, review = service.send_group(gid, file={"name":"brief.md", "content":"Earlier request"})
        try:
            latest = service.publish_task(gid, "Updated request")
        finally:
            release.set()
        assert review.result(5)["kind"] == "task_brief"
    with GroupService(tmp_path) as reopened:
        group = reopened.get_group(gid)
        assert group["goal"] == "Updated request"
        assert group["goal_source"] == latest["sequence"]
        assert not reopened._model_messages(gid, "lead", 0)


@pytest.mark.parametrize("channel,caption", [
    ("group", "Compare all three files"), ("mention", ""), ("direct", "Use the third result")
])
def test_batch_is_one_message_and_one_routed_reply(tmp_path, channel, caption):
    calls = []
    files = [{"name": name, "content": content} for name, content in
             [("notes.txt", "first note"), ("notes.txt", "second note"), ("example.py", "answer = 42")]]

    class Model:
        def __init__(self, scope, aid):
            self.identity = (scope, aid)

        def complete_structured(self, messages, schema):
            calls.append(self.identity)
            context = json.loads(messages[1].content)
            assert context["caption"] == (caption or "请查看附件")
            body = json.loads(messages[2].content)["body"]
            assert [item["name"] for item in context["files"]] == [f["name"] for f in files]
            for item, original in zip(context["files"], files):
                start = item["offset"]
                assert body[start:start + item["chars"]] == original["content"]
            return decision("task" if channel == "group" else "reply", "Combined result")

    with GroupService(tmp_path, model_factory=Model) as service:
        gid = service.create_group(members=["writer"])["id"]
        dm = service.open_direct("writer")["id"]
        if channel == "direct":
            sent, future = service.send_direct(dm, caption, files=files)
            scope, responder = dm, "writer"
        else:
            responder = "lead" if channel == "group" else "writer"
            sent, future = service.send_group(gid, caption, files=files,
                                              mention=None if channel == "group" else responder)
            scope = gid
        future.result(5)
        assert calls == [(scope, responder)]
        history = service.direct_messages(dm) if channel == "direct" else service.messages(gid)
        assert len(history) == 2 and history[0]["files"] == sent["files"]
        assert len({ref["id"] for ref in sent["files"]}) == 3
        for ref, original in zip(sent["files"], files):
            result = service.read_file(scope, ref["id"])
            assert base64.b64decode(result["data"]).decode() == original["content"]
            with pytest.raises(KeyError):
                service.read_file(gid if channel == "direct" else dm, ref["id"])
        if channel == "group":
            assert "example.py" in service.get_group(gid)["goal"]
        if channel != "direct":
            read = service.read_human_message
            assert read(gid, "writer", sent["sequence"])["files"] == sent["files"]
            assert read(gid, "writer", sent["sequence"], file_id=sent["files"][1]["id"])["text"] == "second note"
            with pytest.raises(KeyError):
                read(gid, "writer", sent["sequence"], file_id="unrelated")


def test_invalid_batch_leaves_no_message_or_partial_files(tmp_path):
    with GroupService(tmp_path) as service:
        gid = service.create_group()["id"]
        good = {"name": "ok.txt", "content": "accepted alone"}
        with pytest.raises(ValueError):
            service.send_group(gid, "caption", files=[good, {"name": "bad.txt", "content": chr(0)}])
        assert not service.messages(gid)
        assert not (service._group_path(gid) / "files/attachments").exists()
        # A rejection after writing the files must also undo their registration and storage.
        with pytest.raises(ValueError):
            service.post_message(gid, "caption", files=[good], as_task=True)
        assert not list((service._group_path(gid) / "files/attachments").iterdir())
        with service._connect() as db:
            assert db.execute("SELECT COUNT(*) FROM files WHERE group_id=?", (gid,)).fetchone()[0] == 0
