"""The UI's human channel must really wait, and really record the answer."""

import threading
import time
from pathlib import Path

import pytest

from agentevo import Question
from ui.server import UIHumanChannel, Workbench


def test_ui_human_channel_waits_for_the_answer() -> None:
    channel = UIHumanChannel(timeout_sec=5)
    question = Question(
        agent_name="lead",
        task_id="task-1",
        text="Allow this capability change?",
        options=("yes", "no"),
        critical=True,
    )
    holder: dict = {}

    def ask() -> None:
        holder["answer"] = channel.ask(question)

    thread = threading.Thread(target=ask)
    thread.start()
    for _ in range(50):
        pending = channel.pending_view()
        if pending:
            break
        time.sleep(0.01)
    assert pending
    assert channel.answer(pending[0]["id"], " yes ")
    thread.join(timeout=2)
    assert holder["answer"].text == "yes"
    assert holder["answer"].answered_by == "human:ui"
    assert channel.pending_view() == []


@pytest.mark.skipif(
    not Path("/var/run/docker.sock").exists(),
    reason="the unified sandbox requires Docker",
)
def test_context_preview_is_role_scoped_and_bounded(tmp_path: Path) -> None:
    workbench = Workbench(work_root=tmp_path, sandbox="docker")
    try:
        workbench.scenario.room.post("lead", "x" * 20_000, kind="chat")
        view = workbench.context_view("worker_1")
        assert view["kind"] == "worker"
        assert [section["id"] for section in view["sections"]] == [
            "role",
            "task",
            "assets",
            "room",
        ]
        assert view["used_chars"] <= view["budget_chars"]
        assert "600" in view["sections"][3]["label"]
    finally:
        workbench.scenario.close()
