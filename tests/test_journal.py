"""Durability and corruption tolerance for the append-only logs.

These are the properties that decide whether the store is safe to keep real
data in, so they get asserted rather than assumed:

* a completed append is fsynced, not left in the page cache;
* a torn last line cannot swallow the record appended after it;
* an unreadable line anywhere does not make the store unloadable, and is
  preserved rather than discarded;
* writing does not get slower as history grows -- the write path used to
  rebuild the whole projection, measured at 0.42 ms with 100 episodes and
  8.81 ms with 2,000.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from agentevo import doctor
from agentevo.journal import append_line, corrupt_path, heal_torn_tail, scan
from agentevo.memory import AgentMemory, Episode
from agentevo.team import Team


def _episode(index: int) -> Episode:
    return Episode(
        episode_id="",
        agent_id="a",
        task_id=f"t{index}",
        task_family="f",
        task_description="d",
        outcome="success",
        score=1.0,
        duration_sec=0.0,
    )


# ---------------------------------------------------------------------------
# durability
# ---------------------------------------------------------------------------
def test_an_append_is_flushed_and_fsynced(tmp_path: Path, monkeypatch) -> None:
    """A completed append must be on disk, not in the page cache.

    Asserted by watching the syscall rather than by timing: ``fsync`` being
    called is the property, and a test that only checked "the bytes are
    readable" would pass without it, because the writer's own page cache
    serves them back.
    """
    seen: list[int] = []
    real_fsync = os.fsync

    def spy(fd: int) -> None:
        seen.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy)
    append_line(tmp_path / "log.jsonl", {"k": 1})
    assert seen, "append_line did not fsync"


def test_fsync_can_be_turned_off_for_bulk_writes(tmp_path: Path, monkeypatch) -> None:
    seen: list[int] = []
    monkeypatch.setattr(os, "fsync", lambda fd: seen.append(fd))
    append_line(tmp_path / "log.jsonl", {"k": 1}, fsync=False)
    assert seen == []


# ---------------------------------------------------------------------------
# a torn tail must not eat the next record
# ---------------------------------------------------------------------------
def test_a_torn_tail_is_moved_aside_before_the_next_append(tmp_path: Path) -> None:
    """The bug this fixes: appending after a torn line concatenates them.

    Observed before the fix: a store whose last line was half-written accepted a
    new episode and then still reported the same episode count, because the new
    record had been glued onto the fragment and both became unreadable.
    """
    path = tmp_path / "log.jsonl"
    append_line(path, {"n": 1})
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"n": 2')  # torn: no newline, no closing brace

    append_line(path, {"n": 3})

    good, bad, unsupported = scan(path)
    # The log itself is clean again: the fragment was moved aside *before* the
    # append, which is the whole point. Nothing is lost -- it is in the sidecar.
    assert [row["n"] for row in good] == [1, 3]
    assert bad == []
    assert unsupported == []
    quarantined = corrupt_path(path).read_text(encoding="utf-8").strip().splitlines()
    assert len(quarantined) == 1
    assert json.loads(quarantined[0])["raw"] == '{"n": 2'


def test_a_reload_does_not_double_count_the_same_bad_line(tmp_path: Path) -> None:
    """A full rebuild re-reads every line, so the count must start over.

    ``corrupt`` is what the doctor and the health document report as "unreadable
    lines", and a *number of lines* that grows every time the file is reloaded
    is worse than no number: it points at damage that is not there.
    """
    (tmp_path / "episodes.jsonl").write_text(
        '{"episode_id":"ep-00001","agent_id":"a","task_id":"t","task_family":"f",'
        '"task_description":"d","outcome":"success","score":1.0,"duration_sec":0.0}\n'
        "{oops\n",
        encoding="utf-8",
    )
    memory = AgentMemory("a", tmp_path)
    assert memory.corrupt_lines == 1
    memory._load_all()  # the full-rebuild path
    assert memory.corrupt_lines == 1, "the same bad line was counted twice"


def test_healing_a_clean_file_is_a_no_op(tmp_path: Path) -> None:
    path = tmp_path / "log.jsonl"
    append_line(path, {"n": 1})
    before = path.read_bytes()
    assert heal_torn_tail(path) == 0
    assert path.read_bytes() == before
    assert not corrupt_path(path).exists()


def test_healing_an_empty_or_missing_file_is_a_no_op(tmp_path: Path) -> None:
    assert heal_torn_tail(tmp_path / "missing.jsonl") == 0
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    assert heal_torn_tail(empty) == 0


# ---------------------------------------------------------------------------
# an unreadable line must not take the store down with it
# ---------------------------------------------------------------------------
def test_a_store_with_a_garbage_line_still_loads(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "m")
    for index in range(3):
        memory.record_episode(_episode(index))
    path = memory.episodes_path
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[1] = "NOT JSON AT ALL"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    reloaded = AgentMemory("a", tmp_path / "m")
    assert len(reloaded.episodes()) == 2
    assert reloaded.corrupt_lines == 1
    assert corrupt_path(path).exists()


def test_a_torn_last_line_is_left_alone_rather_than_quarantined(
    tmp_path: Path,
) -> None:
    """A partial tail may be a writer mid-append, so it is not consumed."""
    memory = AgentMemory("a", tmp_path / "m")
    memory.record_episode(_episode(0))
    path = memory.episodes_path
    path.write_text(path.read_text(encoding="utf-8") + '{"episode_id": "ep-0000')

    reloaded = AgentMemory("a", tmp_path / "m")
    assert len(reloaded.episodes()) == 1
    assert reloaded.corrupt_lines == 0, "a trailing fragment is not yet corruption"


def test_a_team_log_with_a_bad_line_still_loads(tmp_path: Path) -> None:
    log = tmp_path / "team.jsonl"
    team = Team(log)
    team.add_member("a", role="teammate")
    team.add_task("x")
    log.write_text(log.read_text(encoding="utf-8") + "{broken\n", encoding="utf-8")

    reopened = Team(log)
    assert len(reopened.roster()) == 1
    assert len(reopened.list_tasks()) == 1
    assert reopened.add_member("b", role="teammate").name == "b"


# ---------------------------------------------------------------------------
# the write path must not grow with history
# ---------------------------------------------------------------------------
def test_writing_does_not_slow_down_as_history_grows(tmp_path: Path) -> None:
    """The regression guard for the O(n)-per-write design.

    The write path used to rebuild the entire projection from the log, so every
    append re-read everything ever recorded. The threshold is deliberately loose
    because the thing being detected is a *trend*, not a latency: a fixed
    millisecond budget would be a test of the machine.
    """
    memory = AgentMemory("a", tmp_path / "m")

    def mean_append_ms(rounds: int) -> float:
        started = time.perf_counter()
        for _ in range(rounds):
            memory.record_episode(_episode(0))
        return (time.perf_counter() - started) * 1000 / rounds

    mean_append_ms(200)  # warm up
    early = mean_append_ms(200)
    for _ in range(3000):
        memory.record_episode(_episode(0))
    late = mean_append_ms(200)

    assert late < early * 4, (
        f"write cost grew with history: {early:.2f} ms -> {late:.2f} ms. "
        "The append path is reading the whole log again."
    )


def test_a_replaced_log_is_noticed_and_rebuilt(tmp_path: Path) -> None:
    """Tailing must not survive its file being swapped underneath it."""
    log = tmp_path / "team.jsonl"
    team = Team(log)
    team.add_member("a", role="teammate")
    second = Team(log)
    assert [m.name for m in second.roster()] == ["a"]

    other = tmp_path / "other.jsonl"
    fresh = Team(other)
    fresh.add_member("z", role="teammate")
    # Replace rather than edit: an atomic rename is how a repair writes, and it
    # is the case a size check alone would miss when the lengths match.
    os.replace(other, log)

    second.add_member("b", role="teammate")
    assert {m.name for m in second.roster()} == {"z", "b"}, (
        "a rewritten log has to trigger a rebuild, not a patch"
    )


# ---------------------------------------------------------------------------
# the doctor
# ---------------------------------------------------------------------------
def test_the_doctor_reports_then_repairs(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "memory" / "a")
    memory.record_episode(_episode(0))
    memory.episodes_path.write_text(
        memory.episodes_path.read_text(encoding="utf-8") + "BROKEN\n", encoding="utf-8"
    )

    findings = doctor.examine(tmp_path)
    assert [f.broken for f in findings] == [1]
    assert all(not f.repaired for f in findings)
    assert "unreadable" in doctor.render(findings, root=tmp_path)

    repaired = doctor.examine(tmp_path, repair=True)
    assert all(f.repaired for f in repaired)
    assert doctor.examine(tmp_path)[0].broken == 0
    assert "BROKEN" in corrupt_path(memory.episodes_path).read_text(encoding="utf-8")


def test_the_doctor_command_exits_zero_when_clean(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "memory" / "a")
    memory.record_episode(_episode(0))
    src = str(Path(__file__).resolve().parents[1] / "src")
    proc = subprocess.run(
        [sys.executable, "-m", "agentevo.doctor", "--root", str(tmp_path), "--json"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": src},
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["logs"] and all(entry["healthy"] for entry in payload["logs"])


def test_the_doctor_exits_two_when_damage_is_left_unrepaired(tmp_path: Path) -> None:
    memory = AgentMemory("a", tmp_path / "memory" / "a")
    memory.record_episode(_episode(0))
    memory.episodes_path.write_text(
        memory.episodes_path.read_text(encoding="utf-8") + "BROKEN\n", encoding="utf-8"
    )
    assert doctor.main(["--root", str(tmp_path), "--json"]) == 2
    assert doctor.main(["--root", str(tmp_path), "--repair"]) == 0
