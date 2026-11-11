"""The UI's human channel must really wait, and really record the answer."""

import threading
import time

from agentevo import Question
from ui.server import UIHumanChannel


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
