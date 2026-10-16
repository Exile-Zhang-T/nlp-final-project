"""Several agents working at the same time, without corrupting the store.

The project could claim "a team of agents" while only ever running them one
after another, and for a long time it did: the task board survived concurrent
writers (that was measured with six processes) but no execution path had ever
run two sub-tasks at once, so nothing else on the write path had been asked to
be safe under threads.

These tests are about the two things that can go wrong, and they are different
problems:

* **Correctness.** Two agents writing to one log must not lose, duplicate or
  interleave records, and one agent must never be handed two sub-tasks at once.
* **Semantics.** Parallel execution changes *when* memory is distilled, and
  distilled memory is what later tasks read. It is an experimental variable,
  not a speed knob -- see ``test_distillation_timing_is_the_difference``.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from agentevo import RuleLLM, build_scenario, load_dev_set
from agentevo.journal import append_line, read_records
from agentevo.mock import make_responder
from agentevo.metrics import Metrics, RunRecord
from agentevo.room import Room
from agentevo.team import Team


class _SlowRuleLLM(RuleLLM):
    """A rule model that takes measurable time, so overlap is observable.

    The fast mock is CPU-bound and the GIL serialises it well enough that
    "parallel" and "sequential" look identical. Sleeping is what makes a
    second thread actually visible.
    """

    delay: float = 0.08
    threads: list[int]

    def __init__(
        self, responder, *, name: str, threads: list[int], delay: float = 0.08
    ) -> None:
        super().__init__(responder, name=name)
        self.threads = threads
        self.delay = delay

    def complete(self, messages):  # type: ignore[override]
        self.threads.append(threading.get_ident())
        time.sleep(self.delay)
        return super().complete(messages)


def _slow_scenario(
    root: Path,
    *,
    delay: float = 0.08,
    teammates=None,
) -> tuple[object, list[int]]:
    """A scenario whose model takes measurable time.

    ``delay`` is a parameter because the two tests that need many sub-tasks
    would otherwise spend most of the suite's wall clock asleep: at 0.08 s per
    call, a 40-task run is half a minute, and the mutation harness runs the
    whole suite once per mutation.
    """
    threads: list[int] = []
    keyword = {} if teammates is None else {"teammates": teammates}
    scenario = build_scenario(
        root,
        llm_factory=lambda name: _SlowRuleLLM(
            make_responder(), name=f"mock:{name}", threads=threads, delay=delay
        ),
        **keyword,
    )
    return scenario, threads


def _note_specs(count: int = 4):
    return [spec for spec in load_dev_set() if spec.family == "note_taking"][:count]


# ---------------------------------------------------------------------------
# it really is concurrent
# ---------------------------------------------------------------------------
def test_parallel_overlaps_independent_work(tmp_path: Path) -> None:
    """Two agents on two tasks take about as long as one task, not two."""
    specs = _note_specs()
    assert len(specs) >= 2

    sequential_scenario, _ = _slow_scenario(tmp_path / "one")
    start = time.monotonic()
    sequential_scenario.run_specs(specs, run_label="seq")
    sequential = time.monotonic() - start

    parallel_scenario, threads = _slow_scenario(tmp_path / "many")
    start = time.monotonic()
    parallel_scenario.run_specs(specs, run_label="par", parallel=4)
    concurrent = time.monotonic() - start

    assert parallel_scenario.orchestrator.agents  # sanity: a roster exists
    assert concurrent < sequential * 0.8, (
        f"parallel={concurrent:.2f}s was not meaningfully faster than "
        f"sequential={sequential:.2f}s"
    )
    # More than one thread really did the work, which wall-clock alone cannot
    # distinguish from "one thread that got faster".
    assert len(set(threads)) >= 2


def test_one_agent_never_runs_two_sub_tasks_at_once(tmp_path: Path) -> None:
    """The whole point of the per-agent lock.

    An ``Agent`` holds one workspace and one conversation. Two threads inside
    it would write both tasks' artifacts into the same files and hand the model
    a history that belongs to neither task -- results that are worse than slow,
    because they look plausible.
    """
    scenario, _ = _slow_scenario(tmp_path / "run")
    agents = scenario.orchestrator.agents

    active: dict[str, int] = {}
    peak: dict[str, int] = {}
    guard = threading.Lock()
    original = {name: agent.run for name, agent in agents.items()}

    def traced(name: str, agent):
        def wrapper(**kwargs):
            with guard:
                active[name] = active.get(name, 0) + 1
                peak[name] = max(peak.get(name, 0), active[name])
            try:
                time.sleep(0.02)  # widen the window for a would-be overlap
                return original[name](**kwargs)
            finally:
                with guard:
                    active[name] -= 1

        return wrapper

    for name, agent in agents.items():
        agent.run = traced(name, agent)  # type: ignore[method-assign]

    # Every note task is claimed by one of the two note-capable teammates, so
    # at least one of them gets two tasks and both must be serialised.
    specs = _note_specs(4)
    scenario.run_specs(specs, run_label="par", parallel=4)

    assert peak, "no agent ran at all"
    assert max(peak.values()) == 1, f"an agent ran two sub-tasks at once: {peak}"


def test_parallel_keeps_the_plan_order_in_the_result(tmp_path: Path) -> None:
    """Two runs of one task set must produce comparable reports.

    Completion order varies; the reported order must not, or a diff between two
    runs is dominated by noise that says nothing about the experiment.
    """
    specs = load_dev_set()[:8]
    scenario, _ = _slow_scenario(tmp_path / "run")
    goal = scenario.run_specs(specs, run_label="par", parallel=4)
    assert [step.step.title for step in goal.steps] == [spec.task_id for spec in specs]


def test_parallel_respects_dependencies(tmp_path: Path) -> None:
    """A chained plan stays a pipeline no matter how wide the pool is."""
    scenario, _ = _slow_scenario(tmp_path / "run")
    specs = load_dev_set()[:4]
    goal = scenario.run_specs(
        specs, run_label="chain", parallel=4, chain_dependencies=True
    )
    assert [step.step.title for step in goal.steps] == [s.task_id for s in specs]
    # The board recorded the pipeline, which is what the scheduler read. The
    # board's own ids are generated, so the dependency chain is expressed in
    # those rather than in the spec ids.
    board_ids = [step.step.task_id for step in goal.steps]
    board = {task.task_id: task for task in scenario.team.list_tasks()}
    for index, board_id in enumerate(board_ids[1:], start=1):
        assert board[board_id].deps == (board_ids[index - 1],)


def test_a_dependent_step_never_starts_before_its_dependency_finishes(
    tmp_path: Path,
) -> None:
    """The ordering above is only worth asserting if the run honoured it."""
    scenario, _ = _slow_scenario(tmp_path / "run")
    specs = load_dev_set()[:4]

    started: list[tuple[str, float]] = []
    finished: list[tuple[str, float]] = []
    guard = threading.Lock()
    started_at = time.monotonic()
    original = scenario.orchestrator._execute_step

    def traced(step, spec, **kwargs):
        with guard:
            started.append((step.task_id, time.monotonic() - started_at))
        try:
            return original(step, spec, **kwargs)
        finally:
            with guard:
                finished.append((step.task_id, time.monotonic() - started_at))

    scenario.orchestrator._execute_step = traced  # type: ignore[method-assign]
    goal = scenario.run_specs(
        specs, run_label="chain", parallel=4, chain_dependencies=True
    )
    board_ids = [step.step.task_id for step in goal.steps]
    start_of = dict(started)
    end_of = dict(finished)
    for index, board_id in enumerate(board_ids[1:], start=1):
        assert start_of[board_id] >= end_of[board_ids[index - 1]] - 1e-6


# ---------------------------------------------------------------------------
# and it changes the experiment, which is a finding rather than a bug
# ---------------------------------------------------------------------------
def test_parallel_and_sequential_agree_without_distillation(tmp_path: Path) -> None:
    """Order is the only variable, so removing it removes the difference."""
    specs = load_dev_set()[:12]

    sequential, _ = _slow_scenario(tmp_path / "seq", delay=0.01)
    sequential.run_specs(specs, run_label="seq", distill_every=0)
    sequential_outcomes = {
        record.task_id: record.outcome for record in sequential.metrics.records()
    }

    parallel, _ = _slow_scenario(tmp_path / "par", delay=0.01)
    parallel.run_specs(specs, run_label="par", distill_every=0, parallel=4)
    parallel_outcomes = {
        record.task_id: record.outcome for record in parallel.metrics.records()
    }

    assert sequential_outcomes == parallel_outcomes


def test_distillation_is_why_the_schedule_matters(tmp_path: Path) -> None:
    """A distilled lesson is written *during* a run and read by later tasks.

    So "which tasks got the benefit of experience" is a function of the order
    they ran in. Running two agents at once changes that order, which makes
    ``parallel`` an experimental variable rather than a speed setting: measured
    on the 40-task dev set with ``distill_every=1``, a four-wide run differed
    from the sequential one on one task, and repeating the parallel run did not
    reproduce itself.

    What is asserted here is the part that is stable, and the part that makes
    the difference safe: sequential execution *is* reproducible, and the
    default is sequential, so nothing that does not opt in can be affected.
    """
    specs = load_dev_set()[:10]

    first, _ = _slow_scenario(tmp_path / "seq1", delay=0.01)
    first.run_specs(specs, run_label="seq", distill_every=1)
    second, _ = _slow_scenario(tmp_path / "seq2", delay=0.01)
    second.run_specs(specs, run_label="seq", distill_every=1)
    assert [r.outcome for r in first.metrics.records()] == [
        r.outcome for r in second.metrics.records()
    ]

    # A parallel run is still a complete, valid, fully recorded run.
    parallel, _ = _slow_scenario(tmp_path / "par", delay=0.01)
    goal = parallel.run_specs(specs, run_label="par", distill_every=1, parallel=4)
    assert len(goal.steps) == len(specs)
    assert len(parallel.metrics.records()) == len(specs)


def test_the_recorded_attempt_index_belongs_to_the_task_that_ran(
    tmp_path: Path,
) -> None:
    """The attempt number is part of the evidence, not decoration.

    The report's evolution curve groups runs by ``attempt_index`` -- "the third
    time this family was tried" is the whole basis of the claim that memory
    compounds. Reading that counter inside the worker instead of carrying it
    from the submission made it depend on how far the scheduler had got: with
    four tasks of one family in flight, every one of them could record itself
    as attempt 4, and the curve would then say something that never happened.

    **This defect is not in the mutation list, on purpose.** It was found by
    re-reading the diff rather than by a test, and whether it manifests depends
    on whether a worker thread is scheduled before the main loop finishes
    submitting -- measured at 1 of 3 under load and 0 of 12 on an idle machine.
    A mutation that is a coin flip would make that file's headline number
    meaningless, so what is asserted here is the strong property instead: each
    task records *its own* number. An earlier version of this test checked only
    that the numbers were ``{1..n}``, which the permutation ``[4, 2, 1, 3]``
    satisfies -- so it passed on code that was wrong.
    """
    # Four agents that can all take the same family, and four tasks of it, so
    # all four are submitted before the first one finishes. With the default
    # two-agent roster the third task cannot even be *submitted* until one of
    # the first two completes -- and then the worker's late read happens to
    # return the right number anyway, which is exactly why this test did not
    # catch the bug it was written for until the roster was widened.
    roster = tuple((f"worker{index}", ("note_taking",)) for index in range(4))
    specs = [spec for spec in load_dev_set() if spec.family == "note_taking"][:4]
    assert len(specs) == 4
    scenario, _ = _slow_scenario(tmp_path / "run", delay=0.05, teammates=roster)
    scenario.run_specs(specs, run_label="par", parallel=4, distill_every=0)

    # Which attempt each task *is*, from the plan: the first task of a family is
    # attempt 1, the second is attempt 2, and so on.
    expected: dict[str, int] = {}
    per_family: dict[str, int] = {}
    for spec in specs:
        per_family[spec.family] = per_family.get(spec.family, 0) + 1
        expected[spec.task_id] = per_family[spec.family]

    recorded = {record.task_id: record.attempt_index for record in scenario.metrics.records()}
    assert recorded, "no runs were recorded"
    # The assertion is on the *assignment*, not on the set of numbers. Checking
    # that the numbers are {1,2,3,4} passes even when each task got somebody
    # else's number -- which is exactly the shape of the defect: the mutation
    # permuted the values and left the multiset intact, and an earlier version
    # of this test called that a pass.
    wrong = {
        task_id: (index, expected[task_id])
        for task_id, index in recorded.items()
        if expected.get(task_id) != index
    }
    assert not wrong, (
        f"task(s) recorded someone else's attempt number (got, expected): {wrong}"
    )


def test_parallel_is_off_unless_someone_asks_for_it(tmp_path: Path) -> None:
    """The safety property behind the finding above.

    Every evaluation in this repository goes through ``Scenario.run_specs``
    without naming ``parallel``, so the experiments stay on the reproducible
    path. If that default ever flipped, every recorded result would silently
    stop being comparable with the ones before it.
    """
    import inspect

    from agentevo import orchestrator as module

    assert (
        inspect.signature(module.Orchestrator.run_specs)
        .parameters["parallel"]
        .default
        == 0
    )
    assert (
        inspect.signature(type(build_scenario(tmp_path / "s")).run_specs)
        .parameters["parallel"]
        .default
        == 0
    )


# ---------------------------------------------------------------------------
# the stores two threads share
# ---------------------------------------------------------------------------
def test_concurrent_appends_do_not_interleave(tmp_path: Path) -> None:
    """Large records, many threads, one file.

    ``O_APPEND`` makes the offset update atomic but not the data write, and the
    real run logs here contain records over 4 KB -- enough for two concurrent
    appends to weave into a single unreadable line. The writer now takes a lock;
    this asserts the result, not the mechanism.
    """
    path = tmp_path / "log.jsonl"
    writers, each = 8, 25

    def write(worker: int) -> None:
        for index in range(each):
            append_line(
                path,
                {"worker": worker, "index": index, "payload": "x" * 8000},
                fsync=False,
            )

    with ThreadPoolExecutor(max_workers=writers) as pool:
        list(pool.map(write, range(writers)))

    records = read_records(path)
    assert len(records) == writers * each
    assert {(r["worker"], r["index"]) for r in records} == {
        (worker, index) for worker in range(writers) for index in range(each)
    }
    assert all(len(r["payload"]) == 8000 for r in records)


def test_the_room_numbers_messages_once(tmp_path: Path) -> None:
    """Two agents posting at once must not take the same message id."""
    room = Room("r", log_path=tmp_path / "room.jsonl")
    for name in ("a", "b", "c", "d"):
        room.join(name)

    def post(name: str) -> None:
        for index in range(15):
            room.post(name, f"{name}-{index}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(post, ("a", "b", "c", "d")))

    transcript = room.transcript()
    assert len(transcript) == 60
    assert len({m.message_id for m in transcript}) == 60
    assert [m.sequence for m in transcript] == list(range(1, 61))
    # The log and the transcript agree, so a restart replays the same room.
    assert len(Room("r", log_path=tmp_path / "room.jsonl").transcript()) == 60


def test_the_team_board_survives_threads(tmp_path: Path) -> None:
    """Claims from several threads produce exactly one winner per task."""
    team = Team(tmp_path / "team.jsonl")
    for name in ("a", "b", "c", "d"):
        team.add_member(name)
    tasks = [team.add_task(title=f"t{i}") for i in range(8)]

    winners: list[str] = []
    guard = threading.Lock()

    def claim(worker: str) -> None:
        for task in tasks:
            board = team.get_task(task.task_id)
            try:
                team.claim(
                    task.task_id, worker, expected_revision=board.revision
                )
            except Exception:
                continue
            with guard:
                winners.append(task.task_id)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(claim, ("a", "b", "c", "d")))

    assert sorted(winners) == sorted({task.task_id for task in tasks})
    reloaded = Team(tmp_path / "team.jsonl")
    # Every task has exactly one owner, and the log replays to the same board
    # the threads ended with -- a second reader cannot see a different winner.
    owners = [reloaded.get_task(task.task_id).owner for task in tasks]
    assert all(owner is not None for owner in owners)
    assert owners == [team.get_task(task.task_id).owner for task in tasks]
    assert all(reloaded.get_task(t.task_id).status == "in_progress" for t in tasks)


def test_metrics_from_several_threads_are_all_recorded(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    metrics = Metrics(path)

    def record(worker: int) -> None:
        for index in range(20):
            metrics.record(
                RunRecord(
                    task_id=f"{worker}-{index}",
                    task_family="f",
                    agent_id=f"a{worker}",
                    outcome="success",
                    score=1.0,
                    duration_sec=0.0,
                    num_tool_calls=1,
                    num_retries=0,
                    attempt_index=1,
                    memory_enabled=True,
                    run_label="l",
                )
            )

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(record, range(4)))

    assert len(metrics.records()) == 80
    assert len(Metrics.from_jsonl(path)) == 80
    assert len({line for line in path.read_text().splitlines()}) == 80


def test_a_hypothesis_sized_burst_lands_intact(tmp_path: Path) -> None:
    """Whatever the interleaving, the count and the contents must add up."""
    path = tmp_path / "log.jsonl"
    for writers in (1, 3, 6):
        path.unlink(missing_ok=True)
        per_writer = 12

        def write(worker: int) -> None:
            for index in range(per_writer):
                append_line(path, {"w": worker, "i": index}, fsync=False)

        with ThreadPoolExecutor(max_workers=writers) as pool:
            list(pool.map(write, range(writers)))

        records = read_records(path)
        assert len(records) == writers * per_writer
        assert len({(r["w"], r["i"]) for r in records}) == writers * per_writer


@pytest.mark.parametrize("parallel", [0, 1, 2, 8])
def test_any_parallel_width_still_finishes_every_step(
    tmp_path: Path, parallel: int
) -> None:
    scenario, _ = _slow_scenario(tmp_path / f"p{parallel}")
    specs = load_dev_set()[:6]
    goal = scenario.run_specs(specs, run_label="p", parallel=parallel)
    assert len(goal.steps) == len(specs)
    assert [s.step.title for s in goal.steps] == [s.task_id for s in specs]
    assert len(scenario.metrics.records()) == len(specs)
