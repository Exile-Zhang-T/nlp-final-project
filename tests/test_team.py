"""Team coordination tests: roster, durable mailbox, and the task board.

The two properties that matter most are asserted with generated inputs:

* **Mail is never lost and never duplicated** -- send N messages to an offline
  member, wake it, and account for exactly N.
* **A task never has two owners** -- after any sequence of claim/complete/
  release/cancel operations, no task is owned by more than one live member.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentevo.errors import (
    DependencyCycle,
    DuplicateMember,
    MailboxFull,
    MemberLimitReached,
    MessageTooLarge,
    StaleRevision,
    TaskAlreadyClaimed,
    TaskBlocked,
    TaskLimitReached,
    TeamError,
    UnknownMember,
    UnknownTask,
)
from agentevo.team import Team


@pytest.fixture()
def team(tmp_path: Path) -> Team:
    t = Team(tmp_path / "team.jsonl")
    t.add_member("lead", role="lead", skills=("planning",))
    t.add_member("worker", skills=("writing",))
    return t


# ---------------------------------------------------------------------------
# roster
# ---------------------------------------------------------------------------
def test_roster_lists_lead_first(team: Team) -> None:
    assert [m.name for m in team.roster()] == ["lead", "worker"]
    assert team.roster()[0].is_lead


def test_duplicate_member_is_refused(team: Team) -> None:
    with pytest.raises(DuplicateMember):
        team.add_member("worker")


def test_unknown_member_is_refused(team: Team) -> None:
    with pytest.raises(UnknownMember):
        team.get_member("ghost")


def test_member_limit_is_enforced(tmp_path: Path) -> None:
    t = Team(tmp_path / "t.jsonl", max_members=2)
    t.add_member("a")
    t.add_member("b")
    with pytest.raises(MemberLimitReached):
        t.add_member("c")


def test_skill_lookup(team: Team) -> None:
    assert [m.name for m in team.members_with_skill("writing")] == ["worker"]
    assert team.members_with_skill("nothing") == []


# ---------------------------------------------------------------------------
# mailbox
# ---------------------------------------------------------------------------
def test_message_to_live_member_is_accepted_immediately(team: Team) -> None:
    """An awake recipient still has to *read* the message.

    This used to assert an empty inbox here, on the theory that a live member
    had been handed the message. Nothing in the system did that handing over,
    and ``inbox()`` skipped delivered messages, so a live recipient's mail was
    permanently unreadable. Delivery and reading are now separate steps:
    ``Delivery.status`` reports whether the recipient was awake, and
    ``acknowledge`` is what clears the inbox.
    """
    delivery = team.send("lead", "worker", "please write the draft")
    assert delivery.status == "accepted"
    assert [m.content for m in team.inbox("worker")] == ["please write the draft"]

    team.acknowledge("worker", delivery.message_id)
    assert team.inbox("worker") == []


def test_message_to_offline_member_is_queued_then_delivered(team: Team) -> None:
    team.set_status("worker", "inactive")
    delivery = team.send("lead", "worker", "queued work")
    assert delivery.status == "queued"
    queued = team.inbox("worker")
    assert [m.content for m in queued] == ["queued work"]

    team.set_status("worker", "idle")
    team.acknowledge("worker", delivery.message_id)
    assert team.inbox("worker") == []


def test_acknowledging_twice_is_harmless(team: Team) -> None:
    team.set_status("worker", "inactive")
    delivery = team.send("lead", "worker", "x")
    team.acknowledge("worker", delivery.message_id)
    team.acknowledge("worker", delivery.message_id)
    assert team.inbox("worker") == []


def test_oversized_message_is_refused(tmp_path: Path) -> None:
    t = Team(tmp_path / "t.jsonl", max_message_bytes=32)
    t.add_member("lead", role="lead")
    t.add_member("worker")
    with pytest.raises(MessageTooLarge):
        t.send("lead", "worker", "x" * 64)


def test_mailbox_limit_is_enforced(tmp_path: Path) -> None:
    t = Team(tmp_path / "t.jsonl", max_pending_per_member=2)
    t.add_member("lead", role="lead")
    t.add_member("worker")
    t.set_status("worker", "inactive")
    t.send("lead", "worker", "1")
    t.send("lead", "worker", "2")
    with pytest.raises(MailboxFull):
        t.send("lead", "worker", "3")


def test_sending_to_unknown_member_is_refused(team: Team) -> None:
    with pytest.raises(UnknownMember):
        team.send("lead", "ghost", "hi")


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(count=st.integers(min_value=1, max_value=12))
def test_no_message_is_lost_or_duplicated(tmp_path: Path, count: int) -> None:
    # hypothesis replays the body with the same tmp_path, so each example needs
    # its own log file or the second example hits a duplicate-member error.
    import uuid

    t = Team(tmp_path / f"mail-{uuid.uuid4().hex}.jsonl", max_pending_per_member=64)
    t.add_member("lead", role="lead")
    t.add_member("worker")
    t.set_status("worker", "inactive")

    sent = [
        t.send("lead", "worker", f"payload-{index}").message_id
        for index in range(count)
    ]
    queued = [m.message_id for m in t.inbox("worker")]
    assert queued == sent, "queued messages must preserve send order exactly once"
    assert len(set(queued)) == count

    for message_id in queued:
        t.acknowledge("worker", message_id)
    assert t.inbox("worker") == []
    assert len(t.transcript()) == count


# ---------------------------------------------------------------------------
# task board
# ---------------------------------------------------------------------------
def test_task_lifecycle(team: Team) -> None:
    task = team.add_task("write notes", write_scopes=["notes.md"])
    assert task.status == "open" and task.revision == 0

    team.claim(task.task_id, "worker", expected_revision=0)
    assert team.get_task(task.task_id).status == "in_progress"
    assert team.get_task(task.task_id).owner == "worker"

    team.complete(task.task_id, "worker", expected_revision=1)
    final = team.get_task(task.task_id)
    assert final.status == "done" and final.revision == 2


def test_stale_revision_is_rejected(team: Team) -> None:
    task = team.add_task("t")
    team.claim(task.task_id, "worker", expected_revision=0)
    with pytest.raises(StaleRevision):
        team.complete(task.task_id, "worker", expected_revision=0)


def test_second_member_cannot_steal_a_claimed_task(team: Team) -> None:
    team.add_member("other")
    task = team.add_task("t")
    team.claim(task.task_id, "worker", expected_revision=0)
    with pytest.raises(TaskAlreadyClaimed):
        team.claim(task.task_id, "other", expected_revision=1)


def test_blocked_task_cannot_be_claimed(team: Team) -> None:
    first = team.add_task("first")
    second = team.add_task("second", deps=[first.task_id])
    with pytest.raises(TaskBlocked):
        team.claim(second.task_id, "worker", expected_revision=0)
    assert second.task_id in [t.task_id for t in team.list_tasks()]
    assert [t.task_id for t in team.ready_tasks()] == [first.task_id]


def test_dependency_unblocks_after_completion(team: Team) -> None:
    first = team.add_task("first")
    second = team.add_task("second", deps=[first.task_id])
    team.claim(first.task_id, "worker", expected_revision=0)
    team.complete(first.task_id, "worker", expected_revision=1)
    team.claim(second.task_id, "worker", expected_revision=0)
    assert team.get_task(second.task_id).status == "in_progress"


def test_self_dependency_is_rejected(team: Team) -> None:
    task = team.add_task("t")
    with pytest.raises(DependencyCycle):
        team.add_dependency(task.task_id, task.task_id)


def test_cycle_is_rejected(team: Team) -> None:
    a = team.add_task("a")
    b = team.add_task("b", deps=[a.task_id])
    with pytest.raises(DependencyCycle):
        team.add_dependency(a.task_id, b.task_id)


def test_unknown_dependency_is_rejected(team: Team) -> None:
    with pytest.raises(UnknownTask):
        team.add_task("t", deps=["task-999"])


def test_task_limit_is_enforced(tmp_path: Path) -> None:
    t = Team(tmp_path / "t.jsonl", max_tasks=2)
    t.add_member("lead", role="lead")
    t.add_task("a")
    t.add_task("b")
    with pytest.raises(TaskLimitReached):
        t.add_task("c")


def test_release_returns_task_to_the_pool(team: Team) -> None:
    task = team.add_task("t")
    team.claim(task.task_id, "worker", expected_revision=0)
    team.release(task.task_id, "worker", expected_revision=1)
    released = team.get_task(task.task_id)
    assert released.status == "open" and released.owner is None


def test_cancelled_tasks_leave_the_active_list(team: Team) -> None:
    task = team.add_task("t")
    team.cancel(task.task_id, expected_revision=0)
    assert team.list_tasks() == []
    assert [t.task_id for t in team.list_tasks(include_cancelled=True)] == [task.task_id]


def test_overlapping_write_scopes_are_reported(team: Team) -> None:
    a = team.add_task("a", write_scopes=["shared.md"])
    b = team.add_task("b", write_scopes=["shared.md"])
    team.claim(a.task_id, "worker", expected_revision=0)
    team.claim(b.task_id, "worker", expected_revision=0)
    clashes = team.overlapping_scopes()
    assert (a.task_id, b.task_id, "shared.md") in clashes


@settings(max_examples=80, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    actions=st.lists(
        st.sampled_from(["claim", "complete", "release", "cancel"]),
        min_size=1,
        max_size=10,
    )
)
def test_owner_is_never_ambiguous(tmp_path: Path, actions: list[str]) -> None:
    import uuid

    t = Team(tmp_path / f"board-{uuid.uuid4().hex}.jsonl")
    t.add_member("lead", role="lead")
    t.add_member("one")
    t.add_member("two")
    task = t.add_task("shared")
    task_id = task.task_id

    for index, action in enumerate(actions):
        current = t.get_task(task_id)
        member = "one" if index % 2 == 0 else "two"
        try:
            if action == "claim":
                t.claim(task_id, member, expected_revision=current.revision)
            elif action == "complete":
                t.complete(task_id, member, expected_revision=current.revision)
            elif action == "release":
                t.release(task_id, member, expected_revision=current.revision)
            else:
                t.cancel(task_id, expected_revision=current.revision)
        except TeamError:
            # Any documented rejection is fine here; the property under test is
            # that ownership never becomes ambiguous, not which error fires.
            pass

        after = t.get_task(task_id)
        # An owner is either absent or a single known name -- never a set.
        assert after.owner in (None, "one", "two", "lead")
        if after.status == "done" and after.owner is None:
            pytest.fail("a completed task must record who completed it")


# ---------------------------------------------------------------------------
# durability
# ---------------------------------------------------------------------------
def test_state_survives_a_restart(tmp_path: Path) -> None:
    log = tmp_path / "team.jsonl"
    first = Team(log)
    first.add_member("lead", role="lead")
    first.add_member("worker")
    task = first.add_task("persisted", write_scopes=["a.md"])
    first.claim(task.task_id, "worker", expected_revision=0)
    first.set_status("worker", "inactive")
    delivery = first.send("lead", "worker", "queued across restart")

    second = Team(log)
    assert [m.name for m in second.roster()] == ["lead", "worker"]
    reopened = second.get_task(task.task_id)
    assert reopened.status == "in_progress"
    assert reopened.owner == "worker"
    assert [m.content for m in second.inbox("worker")] == ["queued across restart"]
    assert delivery.message_id in {m.message_id for m in second.transcript()}


def test_snapshot_reports_every_section(team: Team) -> None:
    team.add_task("t")
    snapshot = team.snapshot()
    assert {"members", "tasks", "messages", "unread"} <= set(snapshot)


# ---------------------------------------------------------------------------
# compare-and-set under real contention
#
# The board's whole promise is that two members cannot both own a task. That
# had only ever been checked by handing a stale revision to a second caller in
# the same thread -- which tests the comparison, not the concurrency. These two
# tests run the race for real.
# ---------------------------------------------------------------------------
def test_cas_holds_under_thread_contention(tmp_path: Path) -> None:
    team = Team(tmp_path / "team.jsonl")
    for index in range(8):
        team.add_member(f"m{index}", role="teammate")
    task = team.add_task("contended")

    winners: list[str] = []
    refusals: list[str] = []
    barrier = threading.Barrier(8)

    def attempt(name: str) -> None:
        barrier.wait()  # fire together rather than one after another
        try:
            team.claim(task.task_id, name, expected_revision=task.revision)
            winners.append(name)
        except Exception as exc:
            refusals.append(type(exc).__name__)

    threads = [threading.Thread(target=attempt, args=(f"m{i}",)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(winners) == 1, f"exactly one member may claim a task, got {winners}"
    assert set(refusals) == {"StaleRevision"}
    assert team.get_task(task.task_id).owner == winners[0]


def test_cas_holds_across_processes(tmp_path: Path) -> None:
    """The case a single process cannot test.

    Each process projects the log at construction. Without a file lock they all
    see revision 0 and all six believe they claimed the task -- measured before
    the lock existed. This test would have failed then.
    """
    import subprocess
    import sys
    import textwrap

    log = tmp_path / "team.jsonl"
    team = Team(log)
    for index in range(6):
        team.add_member(f"m{index}", role="teammate")
    task = team.add_task("contended")

    src = str(Path(__file__).resolve().parents[1] / "src")
    script = textwrap.dedent(
        f"""
        import sys, time
        sys.path.insert(0, {src!r})
        from agentevo.team import Team
        team = Team({str(log)!r})
        time.sleep(0.4)          # let every process load the same stale view
        try:
            team.claim({task.task_id!r}, sys.argv[1],
                       expected_revision={task.revision})
            print("WON")
        except Exception as exc:
            print("LOST", type(exc).__name__)
        """
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", script, f"m{index}"],
            stdout=subprocess.PIPE,
            text=True,
        )
        for index in range(6)
    ]
    results = [proc.communicate(timeout=60)[0].strip() for proc in procs]

    assert results.count("WON") == 1, f"exactly one process may claim a task: {results}"
    assert all(
        line == "WON" or "StaleRevision" in line for line in results
    ), results


def test_ids_stay_unique_when_processes_write_at_once(tmp_path: Path) -> None:
    """Creating something must allocate its id *inside* the lock.

    ``send`` and ``add_task`` used to compute the next ``msg-NNNN`` / ``task-N``
    from their own in-memory counter and only take the lock to append. Six
    processes that all loaded the empty log therefore all produced
    ``msg-0001`` / ``task-1``: the mailbox returned one message six times and
    five payloads were unrecoverable, and six tasks collapsed into one. The
    compare-and-set path (claim/complete/release) was already correct; this is
    the create path, which is the one the CAS tests could not see.
    """
    import json
    import subprocess
    import sys
    import textwrap

    log = tmp_path / "team.jsonl"
    team = Team(log)
    team.add_member("lead", role="lead")
    for index in range(6):
        team.add_member(f"m{index}", role="teammate")

    src = str(Path(__file__).resolve().parents[1] / "src")
    script = textwrap.dedent(
        f"""
        import sys, time
        sys.path.insert(0, {src!r})
        from agentevo.team import Team
        team = Team({str(log)!r})
        time.sleep(0.4)          # let every process load the same stale view
        delivery = team.send("lead", "m0", "payload " + sys.argv[1])
        task = team.add_task("work " + sys.argv[1])
        print(delivery.message_id, task.task_id)
        """
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", script, f"m{index}"],
            stdout=subprocess.PIPE,
            text=True,
        )
        for index in range(6)
    ]
    lines = [proc.communicate(timeout=60)[0].strip() for proc in procs]
    assert all(lines), f"every writer must report its ids: {lines}"
    message_ids = [line.split()[0] for line in lines]
    task_ids = [line.split()[1] for line in lines]

    assert len(set(message_ids)) == 6, f"message ids collided: {message_ids}"
    assert len(set(task_ids)) == 6, f"task ids collided: {task_ids}"

    replay = Team(log)
    assert [m.message_id for m in replay.transcript()]
    assert len(replay.transcript()) == 6, "no message may be dropped by an id clash"
    assert len(replay.inbox("m0")) == 6, "every message must be readable once"
    assert len({m.content for m in replay.inbox("m0")}) == 6, "no payload may be lost"
    assert sorted(t.task_id for t in replay.list_tasks()) == sorted(task_ids)

    # The log is the artefact that survives a restart, so count it too: six
    # distinct ids in memory could still sit on a file that overwrote itself.
    events = [
        json.loads(line)
        for line in log.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len([e for e in events if e.get("kind") == "message"]) == 6
    assert len([e for e in events if e.get("kind") == "task"]) == 6
