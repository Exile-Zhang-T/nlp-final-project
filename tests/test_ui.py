"""The local web workbench: its API contract, and that it is not a hole.

The UI is a thin shell over the same scenario the CLI builds, so these tests
are about the *seam*: what the page is allowed to ask for, what the server
refuses, and whether a run's snapshot actually carries the story the page
claims to show.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui.server import MAX_TASKS_PER_RUN, RunRegistry, make_server  # noqa: E402


@pytest.fixture()
def ui(tmp_path: Path):
    """A server on an ephemeral port, with runs written into tmp_path."""
    registry = RunRegistry(work_dir=tmp_path / "runs", pace_sec=0.0)
    server = make_server(host="127.0.0.1", port=0, registry=registry)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield base, registry
    finally:
        server.shutdown()
        server.server_close()


def get(base: str, path: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(base + path, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def post(base: str, path: str, payload: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def wait_for(base: str, run_id: str, *, timeout: float = 90.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, body = get(base, f"/api/runs/{run_id}")
        snapshot = json.loads(body)
        if snapshot["status"] != "running":
            return snapshot
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} never finished")


# ---------------------------------------------------------------------------
# the page and the catalogue
# ---------------------------------------------------------------------------
def test_the_page_is_served(ui) -> None:
    base, _ = ui
    status, body = get(base, "/")
    assert status == 200
    text = body.decode("utf-8")
    assert "<title>agentevo</title>" in text
    assert "api/runs" in text, "the page must talk to the API it is served with"


# ---------------------------------------------------------------------------
# the page itself
#
# The API tests above prove the server is right; they say nothing about the
# page, which is where an untested UI usually breaks -- a typo in an element id
# is a null dereference at load time and a blank screen. These checks are
# static because the suite has no browser, but they catch exactly that class.
# ---------------------------------------------------------------------------
def _page() -> tuple[str, str]:
    html = (Path(__file__).resolve().parents[1] / "ui/static/index.html").read_text(
        encoding="utf-8"
    )
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    return html, script


def test_every_element_the_page_touches_exists() -> None:
    html, script = _page()
    markup = html.split("<script>", 1)[0]
    defined = set(re.findall(r'id="([^"]+)"', markup))
    used = set(re.findall(r'\$\("([^"]+)"\)', script)) | set(
        re.findall(r'getElementById\("([^"]+)"\)', script)
    )
    assert used, "the script does not bind to the page at all"
    assert not (used - defined), (
        f"the script binds elements that do not exist: {sorted(used - defined)}"
    )


def test_the_page_only_calls_routes_the_server_serves() -> None:
    _, script = _page()
    targets = re.findall(r'fetch\(\s*[`"]([^`"]+)[`"]', script)
    assert targets, "the page never calls the API"
    for target in targets:
        assert target.startswith("/api/"), target
        # Templates are collapsed to their fixed prefix before comparing.
        if target.startswith("/api/runs/${"):
            continue
        assert target in {"/api/options", "/api/runs"}, target


@pytest.mark.skipif(
    shutil.which("node") is None, reason="node is needed to parse the page script"
)
def test_the_page_script_parses(tmp_path: Path) -> None:
    import subprocess

    _, script = _page()
    path = tmp_path / "page.js"
    path.write_text(script, encoding="utf-8")
    result = subprocess.run(
        ["node", "--check", str(path)], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr


def test_options_describe_what_the_machine_can_do(ui) -> None:
    base, _ = ui
    _, body = get(base, "/api/options")
    options = json.loads(body)
    assert len(options["tools"]) == 11
    assert {row["name"] for row in options["sandboxes"]} == {
        "subprocess",
        "seatbelt",
        "docker",
    }
    assert len(options["families"]) == 12
    # The default selection is the family that demonstrates learning.
    assert options["defaults"]["task_ids"] == [
        "dev-extract-01",
        "dev-extract-02",
        "dev-extract-03",
        "dev-extract-04",
    ]


def test_unknown_paths_are_404(ui) -> None:
    base, _ = ui
    assert get(base, "/api/nope")[0] == 404
    assert get(base, "/api/runs/deadbeef")[0] == 404


# ---------------------------------------------------------------------------
# what the page may ask for
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "payload, fragment",
    [
        ({}, "task_ids"),
        ({"task_ids": []}, "task_ids"),
        ({"task_ids": ["not-a-task"]}, "unknown task id"),
        ({"task_ids": ["dev-note-01"], "sandbox": "teleport"}, "unknown sandbox"),
        ({"task_ids": ["dev-note-01"], "max_steps": 999}, "max_steps"),
        ({"task_ids": ["dev-note-01"], "max_steps": "soon"}, "max_steps"),
        ({"task_ids": ["dev-note-01"], "distill_every": 99}, "distill_every"),
    ],
)
def test_bad_requests_are_refused_not_run(ui, payload: dict, fragment: str) -> None:
    base, _ = ui
    status, body = post(base, "/api/runs", payload)
    assert status == 400, body
    assert fragment in body["error"], body


def test_a_repeated_task_id_runs_once(ui) -> None:
    base, _ = ui
    status, body = post(
        base, "/api/runs", {"task_ids": ["dev-note-01", "dev-note-01"]}
    )
    assert status == 202
    snapshot = wait_for(base, body["run_id"])
    assert snapshot["total"] == 1, "a repeated id must not run twice"
    assert len(snapshot["steps"]) == 1


def test_a_run_is_capped(ui) -> None:
    """A workbench bound: no single click may queue the whole dev set."""
    base, registry = ui
    every_task = [spec.task_id for spec in registry._tasks.values()]
    assert len(every_task) > MAX_TASKS_PER_RUN
    status, body = post(base, "/api/runs", {"task_ids": every_task})
    assert status == 400
    assert "at most" in body["error"]


# ---------------------------------------------------------------------------
# a run, end to end
# ---------------------------------------------------------------------------
def test_a_run_shows_the_learning_story(ui) -> None:
    """The snapshot must carry what the page renders: the whole trace.

    Four ``data_extraction`` tasks: the first two fail, the third succeeds and
    is distilled into a lesson, and the fourth recalls it and passes. If the
    page ever shows less than this, it is showing less than the project does.
    """
    base, _ = ui
    status, body = post(
        base,
        "/api/runs",
        {
            "task_ids": [
                "dev-extract-01",
                "dev-extract-02",
                "dev-extract-03",
                "dev-extract-04",
            ],
            "distill_every": 1,
        },
    )
    assert status == 202
    snapshot = wait_for(base, body["run_id"])

    assert snapshot["status"] == "done", snapshot.get("error")
    assert snapshot["completed"] == snapshot["total"] == 4
    assert [step["outcome"] for step in snapshot["steps"]] == [
        "partial",
        "partial",
        "success",
        "success",
    ]

    # The lesson was distilled...
    lessons = [
        lesson
        for memory in snapshot["memory"].values()
        for lesson in memory["lessons"]
    ]
    assert lessons, "nothing was distilled, so the page would show an empty panel"
    assert lessons[0]["lesson_id"] == "ls-0001"

    # ...and recalled on the fourth task.
    final = snapshot["steps"][-1]
    assert [item["ref_id"] for item in final["recalled"]] == ["ls-0001"]
    assert final["invocations"], "the page's tool-call list would be empty"

    # The shared room saw the delegation, so the transcript is not empty.
    assert len(snapshot["room"]) >= 4
    assert any("delegating" in message["content"] for message in snapshot["room"])
    assert snapshot["roster"], "the team pane would be empty"
    assert snapshot["board"], "the task-board pane would be empty"
    assert snapshot["metrics"]["runs"] == 4


def test_the_memory_switch_changes_the_run(ui) -> None:
    """The page's headline toggle has to do something, or it is decoration."""
    base, _ = ui
    ids = ["dev-extract-01", "dev-extract-02", "dev-extract-03", "dev-extract-04"]

    _, body = post(base, "/api/runs", {"task_ids": ids, "distill_every": 1})
    with_memory = wait_for(base, body["run_id"])
    _, body = post(
        base, "/api/runs", {"task_ids": ids, "distill_every": 1, "memory": False}
    )
    without = wait_for(base, body["run_id"])

    assert with_memory["steps"][-1]["outcome"] == "success"
    assert without["steps"][-1]["outcome"] == "partial", (
        "with retrieval off the fourth task must fall back to exploring"
    )
    assert not without["steps"][-1]["recalled"]


def test_runs_are_written_under_the_configured_directory(ui) -> None:
    base, registry = ui
    _, body = post(base, "/api/runs", {"task_ids": ["dev-note-01"], "distill_every": 0})
    snapshot = wait_for(base, body["run_id"])
    work = Path(snapshot["work_dir"])
    assert work.is_relative_to(registry.work_dir.resolve())
    assert (work / "workspaces").is_dir(), "an agent workspace should exist"
