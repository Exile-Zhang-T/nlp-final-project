"""The on-disk format has a version, and a store survives one.

Every assertion here is a failure that was measured before it was fixed, not a
property that sounded good:

* a record carrying a field this build does not know took the *entire* store
  down, because ``Episode``/``Lesson`` rebuilt with ``cls(**payload)`` and the
  ``TypeError`` escaped past the quarantine;
* a record carrying a stored derived value (``weight``, ``status``) did the
  same, even though this module's own documentation says derived values are
  never stored;
* there was no way to tell "older record" from "record from a newer build", so
  the second kind would have been read as though it were the first.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentevo import doctor
from agentevo.journal import (
    append_line,
    format_version_of,
    read_records,
    scan,
)
from agentevo.memory import AgentMemory
from agentevo.schema import (
    BASE_VERSION,
    DERIVED_FIELDS,
    SCHEMA_KEY,
    SCHEMA_VERSION,
    UnsupportedSchema,
    declared_version,
    needs_migration,
    normalize,
    stamp,
    upgrade,
)


def _episode_payload(**extra) -> dict:
    return {
        "episode_id": "ep-00001",
        "agent_id": "a",
        "task_id": "t",
        "task_family": "f",
        "task_description": "d",
        "outcome": "success",
        "score": 1.0,
        "duration_sec": 0.1,
        **extra,
    }


def _lesson_payload(**extra) -> dict:
    return {
        "lesson_id": "ls-0001",
        "agent_id": "a",
        "task_family": "f",
        "statement": "s",
        **extra,
    }


# ---------------------------------------------------------------------------
# the version envelope
# ---------------------------------------------------------------------------
def test_a_new_record_is_written_with_its_version(tmp_path: Path) -> None:
    path = tmp_path / "log.jsonl"
    append_line(path, {"a": 1})
    assert json.loads(path.read_text().strip())[SCHEMA_KEY] == SCHEMA_VERSION


def test_the_corrupt_sidecar_is_not_stamped(tmp_path: Path) -> None:
    """It is a diagnostic dump, not a record: nothing replays it as data."""
    path = tmp_path / "log.jsonl"
    append_line(path, {"a": 1})
    append_line(path, {"a": 2}, mark_version=False)
    assert SCHEMA_KEY not in json.loads(path.read_text().splitlines()[1])


def test_a_record_without_an_envelope_is_v1_not_an_error() -> None:
    """Every log written before versioning existed is v1. Nothing else."""
    assert declared_version({"a": 1}) == BASE_VERSION
    assert SCHEMA_KEY not in upgrade({"a": 1})


def test_a_malformed_envelope_is_treated_as_v1() -> None:
    """One strange version marker must not make a store unloadable.

    Refusing to load on a marker nobody can write is the brittleness this
    module exists to remove, so a bad value degrades to "old" rather than
    raising.
    """
    for bad in ("two", None, 2.5, True, [2]):
        assert declared_version({SCHEMA_KEY: bad}) == BASE_VERSION


def test_a_record_from_a_newer_build_is_refused_not_guessed() -> None:
    assert normalize({SCHEMA_KEY: SCHEMA_VERSION + 1, "a": 1}) is None
    with pytest.raises(UnsupportedSchema):
        upgrade({SCHEMA_KEY: SCHEMA_VERSION + 1, "a": 1})


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
@given(
    payload=st.dictionaries(
        st.text(min_size=1).filter(lambda key: key != SCHEMA_KEY),
        st.one_of(st.integers(), st.text(), st.none(), st.booleans()),
        max_size=6,
    )
)
def test_stamping_then_reading_returns_the_same_record(payload: dict) -> None:
    """Additive round trip: what this build writes, this build reads back.

    The property that makes a rollback survivable. It is stated over arbitrary
    payloads rather than one example because the envelope must be transparent
    for *any* record shape, not just the ones that happen to exist today.
    """
    assert normalize(stamp(payload)) == payload


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
@given(
    payload=st.dictionaries(
        st.sampled_from(["episode_id", "score", "weight", "status", "extra"]),
        st.one_of(st.integers(), st.text(), st.none()),
        max_size=5,
    )
)
def test_migration_never_keeps_a_derived_field(payload: dict) -> None:
    """Derived values are recomputable; a stored copy is a second truth."""
    upgraded = normalize(payload)
    assert upgraded is not None
    assert not (DERIVED_FIELDS & set(upgraded))


# ---------------------------------------------------------------------------
# a field from a newer build must not take the store down
# ---------------------------------------------------------------------------
def test_an_unknown_episode_field_does_not_break_the_store(tmp_path: Path) -> None:
    """This raised ``TypeError`` from inside the read callback, measured.

    ``Episode.__init__() got an unexpected keyword argument
    'a_field_from_a_newer_build'`` -- and because that came from the callback
    rather than from ``json.loads``, the tolerant reader could not quarantine
    it and the whole store was unloadable. Adding a field is the *safe*
    direction of a schema change, so it is the one that must not hurt.
    """
    (tmp_path / "episodes.jsonl").write_text(
        json.dumps(_episode_payload(a_field_from_a_newer_build=1)) + "\n",
        encoding="utf-8",
    )
    memory = AgentMemory("a", tmp_path)
    episodes = memory.episodes()
    assert len(episodes) == 1
    # The fields this build does understand are still true; the unknown one is
    # ignored rather than turning the record into garbage.
    assert episodes[0].episode_id == "ep-00001"
    assert episodes[0].task_family == "f"


def test_an_unknown_lesson_field_does_not_break_the_store(tmp_path: Path) -> None:
    (tmp_path / "lessons.jsonl").write_text(
        json.dumps(_lesson_payload(confidence="high")) + "\n", encoding="utf-8"
    )
    memory = AgentMemory("a", tmp_path)
    assert [lesson.lesson_id for lesson in memory.lessons()] == ["ls-0001"]


def test_a_stored_derived_field_is_ignored_not_believed(tmp_path: Path) -> None:
    """``weight``/``status`` are computed from the log, so a stored copy is a lie.

    The module has said "derived, never stored" from the beginning; nothing
    enforced it, and a payload that carried them raised the same ``TypeError``.
    They now load, and -- more importantly -- they do not win. A lesson with no
    feedback has weight 0.5 no matter what the file claims.
    """
    (tmp_path / "lessons.jsonl").write_text(
        json.dumps(_lesson_payload(**{"weight": 0.01, "status": "deprecated"})) + "\n",
        encoding="utf-8",
    )
    memory = AgentMemory("a", tmp_path)
    lesson = memory.get_lesson("ls-0001")
    assert lesson.used_count == 0
    assert lesson.status == "active"
    assert lesson.weight == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# reading a store written by a newer build
# ---------------------------------------------------------------------------
def test_a_future_record_is_skipped_and_counted(tmp_path: Path) -> None:
    (tmp_path / "lessons.jsonl").write_text(
        json.dumps({**_lesson_payload(), SCHEMA_KEY: SCHEMA_VERSION + 7}) + "\n",
        encoding="utf-8",
    )
    memory = AgentMemory("a", tmp_path)
    # The agent still starts, with a short memory rather than no memory...
    assert memory.lessons() == []
    # ...and the shortfall is a number someone can act on rather than silence.
    assert memory.stats()["unsupported_lines"] == 1
    assert memory.stats()["corrupt_lines"] == 0


def test_the_doctor_fails_loudly_on_a_newer_store(tmp_path: Path) -> None:
    (tmp_path / "lessons.jsonl").write_text(
        json.dumps({**_lesson_payload(), SCHEMA_KEY: SCHEMA_VERSION + 7}) + "\n",
        encoding="utf-8",
    )
    findings = doctor.examine(tmp_path)
    assert [f.version for f in findings] == [SCHEMA_VERSION + 7]
    assert [f.unsupported for f in findings] == [1]
    assert not findings[0].readable
    assert "newer build" in doctor.render(findings, root=tmp_path)


def test_migrate_refuses_to_touch_a_newer_store(tmp_path: Path) -> None:
    """Rewriting here would delete the newest records in the store.

    They are perfectly valid -- just not for this build -- so a "repair" that
    dropped them would be data loss dressed up as maintenance.
    """
    path = tmp_path / "lessons.jsonl"
    original = json.dumps({**_lesson_payload(), SCHEMA_KEY: SCHEMA_VERSION + 7}) + "\n"
    path.write_text(original, encoding="utf-8")
    findings = doctor.examine(tmp_path, migrate=True)
    assert path.read_text(encoding="utf-8") == original
    assert findings[0].migrated is False
    assert findings[0].unsupported == 1


def test_a_repair_never_deletes_a_record_from_a_newer_build(tmp_path: Path) -> None:
    """``--repair --migrate`` must not become data loss by accident.

    The rewrite path writes back exactly what ``scan`` returned, and ``scan``
    does not return records it cannot interpret. So a log holding *both* a torn
    line and a future record would have the future record quietly removed by a
    command whose whole purpose is to preserve data -- while the torn line is
    safely quarantined. The guard has to cover the repair path too, not only
    the migration path.
    """
    path = tmp_path / "log.jsonl"
    future = json.dumps({"a": 1, SCHEMA_KEY: SCHEMA_VERSION + 3})
    path.write_text(f'{{"b": 2}}\n{future}\n{{broken\n', encoding="utf-8")

    findings = doctor.examine(tmp_path, repair=True, migrate=True)
    assert path.read_text(encoding="utf-8").count(future) == 1, (
        "a record from a newer build was deleted by a repair"
    )
    assert findings[0].unsupported == 1
    assert not findings[0].repaired
    assert "newer build" in doctor.render(findings, root=tmp_path)


def test_a_repair_still_works_when_there_is_no_future_record(tmp_path: Path) -> None:
    """The guard above must not disable the repair it is guarding."""
    path = tmp_path / "log.jsonl"
    path.write_text('{"b": 2}\n{broken\n', encoding="utf-8")
    findings = doctor.examine(tmp_path, repair=True)
    assert findings[0].repaired
    assert len(read_records(path)) == 1


def test_the_reporting_reader_refuses_a_newer_record(tmp_path: Path) -> None:
    """Report readers stay strict -- a quietly short table is worse than none."""
    path = tmp_path / "runs.jsonl"
    path.write_text(
        json.dumps({"task_id": "t", SCHEMA_KEY: SCHEMA_VERSION + 1}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(UnsupportedSchema):
        read_records(path)


def test_the_reporting_reader_still_names_the_broken_line(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    path.write_text('{"task_id": "t"}\n{not json\n', encoding="utf-8")
    with pytest.raises(ValueError, match="line 2"):
        read_records(path)


# ---------------------------------------------------------------------------
# migration
# ---------------------------------------------------------------------------
def _write_v1_store(root: Path) -> None:
    (root / "episodes.jsonl").write_text(
        json.dumps(
            _episode_payload(a_field_from_a_newer_build=1),
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "lessons.jsonl").write_text(
        json.dumps(_lesson_payload(**{"weight": 0.5, "status": "active"})) + "\n",
        encoding="utf-8",
    )


def test_a_v1_store_reports_as_v1(tmp_path: Path) -> None:
    _write_v1_store(tmp_path)
    assert format_version_of(tmp_path / "episodes.jsonl") == BASE_VERSION
    assert "still at an older format" in doctor.render(
        doctor.examine(tmp_path), root=tmp_path
    )


def test_an_empty_log_does_not_ask_to_be_migrated(tmp_path: Path) -> None:
    """Otherwise every run would claim migration work it did not do."""
    (tmp_path / "empty.jsonl").write_text("", encoding="utf-8")
    assert format_version_of(tmp_path / "empty.jsonl") == SCHEMA_VERSION
    assert needs_migration({"a": 1}) is True  # an unmarked record is v1
    assert needs_migration(stamp({"a": 1})) is False


def test_migrate_rewrites_v1_in_place_and_drops_derived_fields(tmp_path: Path) -> None:
    _write_v1_store(tmp_path)
    findings = doctor.examine(tmp_path, migrate=True)
    assert all(f.migrated for f in findings)
    assert all(f.version == SCHEMA_VERSION for f in findings)

    lesson = json.loads((tmp_path / "lessons.jsonl").read_text().strip())
    assert lesson[SCHEMA_KEY] == SCHEMA_VERSION
    assert "weight" not in lesson and "status" not in lesson
    # An unknown field is not ours to delete: the store keeps what it was given.
    episode = json.loads((tmp_path / "episodes.jsonl").read_text().strip())
    assert episode["a_field_from_a_newer_build"] == 1

    # The store still says the same thing after the rewrite.
    memory = AgentMemory("a", tmp_path)
    assert len(memory.episodes()) == 1
    assert [lesson.lesson_id for lesson in memory.lessons()] == ["ls-0001"]


def test_migrating_twice_is_a_no_op(tmp_path: Path) -> None:
    """An operator should be able to re-run it and be told there is nothing to do."""
    _write_v1_store(tmp_path)
    doctor.examine(tmp_path, migrate=True)
    before = (tmp_path / "lessons.jsonl").read_bytes()
    findings = doctor.examine(tmp_path, migrate=True)
    assert not any(f.migrated for f in findings)
    assert (tmp_path / "lessons.jsonl").read_bytes() == before
    assert "all readable" in doctor.render(findings, root=tmp_path)


def test_a_repair_does_not_downgrade_a_store_to_v1(tmp_path: Path) -> None:
    """The repaired records come back from ``scan`` with the envelope stripped.

    A rewrite that forgot to put it back would silently mark every line as v1,
    which is worse than the damage being repaired.
    """
    path = tmp_path / "log.jsonl"
    append_line(path, {"n": 1})
    with path.open("a", encoding="utf-8") as handle:
        handle.write("{broken\n")
    doctor.examine(tmp_path, repair=True)
    assert format_version_of(path) == SCHEMA_VERSION
    assert json.loads(path.read_text().strip())[SCHEMA_KEY] == SCHEMA_VERSION


# ---------------------------------------------------------------------------
# every log in the store, not just memory's
# ---------------------------------------------------------------------------
def test_the_team_log_is_versioned_too(tmp_path: Path) -> None:
    from agentevo.team import Team

    team = Team(tmp_path / "team.jsonl")
    team.add_task(title="t")
    first = json.loads((tmp_path / "team.jsonl").read_text().splitlines()[0])
    assert first[SCHEMA_KEY] == SCHEMA_VERSION
    assert list(team.list_tasks())  # still replays


def test_the_run_log_is_versioned_too(tmp_path: Path) -> None:
    from agentevo.metrics import Metrics, RunRecord

    path = tmp_path / "runs.jsonl"
    Metrics(path).record(
        RunRecord(
            task_id="t",
            task_family="f",
            agent_id="a",
            outcome="success",
            score=1.0,
            duration_sec=0.1,
            num_tool_calls=1,
            num_retries=0,
            attempt_index=1,
            memory_enabled=True,
            run_label="l",
        )
    )
    assert json.loads(path.read_text().strip())[SCHEMA_KEY] == SCHEMA_VERSION
    assert len(Metrics.from_jsonl(path)) == 1


def test_scan_reports_the_unupgraded_record_shape(tmp_path: Path) -> None:
    """``scan`` hands back records *already upgraded*, so a rewrite is trivial."""
    path = tmp_path / "log.jsonl"
    path.write_text(json.dumps(_lesson_payload(**{"weight": 0.5})) + "\n", "utf-8")
    good, bad, unsupported = scan(path)
    assert bad == [] and unsupported == []
    assert good == [normalize(_lesson_payload(**{"weight": 0.5}))]
    assert "weight" not in good[0]


# ---------------------------------------------------------------------------
# the command line, because that is what an operator actually runs
# ---------------------------------------------------------------------------
def _run_doctor(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    return subprocess.run(
        [sys.executable, "-m", "agentevo.doctor", "--root", str(root), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_the_doctor_reports_a_v1_store_and_migrates_it(tmp_path: Path) -> None:
    _write_v1_store(tmp_path)

    report = _run_doctor(tmp_path)
    assert report.returncode == 0
    assert "still at an older format" in report.stdout

    migrated = _run_doctor(tmp_path, "--migrate")
    assert migrated.returncode == 0
    assert "(migrated)" in migrated.stdout

    clean = _run_doctor(tmp_path)
    assert clean.returncode == 0
    assert "all readable" in clean.stdout


def test_the_doctor_exit_code_separates_the_two_kinds_of_damage(tmp_path: Path) -> None:
    # Unreadable: repairable, and repairing makes it clean.
    (tmp_path / "log.jsonl").write_text('{"n": 1}\n{oops\n', encoding="utf-8")
    assert _run_doctor(tmp_path).returncode == 2
    assert _run_doctor(tmp_path, "--repair").returncode == 0

    # From a newer build: not repairable here, and the code says so even though
    # nothing is *unreadable* in the torn-write sense.
    (tmp_path / "future.jsonl").write_text(
        json.dumps({"a": 1, SCHEMA_KEY: SCHEMA_VERSION + 1}) + "\n", encoding="utf-8"
    )
    noisy = _run_doctor(tmp_path)
    assert noisy.returncode == 2
    assert "newer build" in noisy.stdout


def test_the_doctor_json_output_carries_the_versions(tmp_path: Path) -> None:
    _write_v1_store(tmp_path)
    payload = json.loads(_run_doctor(tmp_path, "--json").stdout)
    assert payload["schema_version"] == SCHEMA_VERSION
    assert {log["version"] for log in payload["logs"]} == {BASE_VERSION}
