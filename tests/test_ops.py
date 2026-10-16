"""Configuration, logging, tracing, and health: the part that runs unattended.

Everything here exists because "it works when I type it" is not the same claim
as "it is running". A setting that silently falls back to its default, a log
that two threads interleave, a health check that says "fine" about a damaged
store -- each of those is found by a person at the worst possible moment
instead of by a script at the right one.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agentevo import build_scenario, load_dev_set
from agentevo.config import ConfigError, Settings
from agentevo.export import health, prometheus
from agentevo.log import LEVELS, UnknownLevel, configure, get_logger, reset
from agentevo.memory import AgentMemory, Episode
from agentevo.metrics import Metrics, RunRecord
from agentevo.schema import SCHEMA_VERSION
from agentevo.trace import Tracer

SRC = str(Path(__file__).resolve().parents[1] / "src")


@pytest.fixture(autouse=True)
def _clean_logging():
    """Logging configuration is process-global, so it must not leak.

    Without this, a test that points logging at a file changes what every later
    test that happens to log writes to -- and the failure shows up somewhere
    else entirely.
    """
    reset()
    yield
    reset()


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------
def test_an_empty_environment_gives_the_documented_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.root == Path.home() / ".agentevo"
    assert settings.sandbox == "guarded"
    assert settings.live_search is False
    assert settings.max_parallel == 4
    assert settings.log_level == "warning"


def test_a_typo_in_a_boolean_is_an_error_not_a_default() -> None:
    """The failure that motivated this module.

    ``AGENTEVO_LIVE_SEARCH=tes`` used to mean "off" -- and "off" is how a real
    network check went unrun for several rounds while the fixture-based tests
    around it stayed green. A value nobody can interpret must not quietly
    select the safer-looking branch.
    """
    for name in ("AGENTEVO_LIVE_SEARCH", "AGENTEVO_DEBUG"):
        with pytest.raises(ConfigError, match=name):
            Settings.from_env({name: "tes"})


@pytest.mark.parametrize(
    "raw,expected",
    [("1", True), ("true", True), ("YES", True), ("on", True),
     ("0", False), ("false", False), ("No", False), ("off", False), ("", False)],
)
def test_boolean_settings_accept_the_usual_spellings(raw: str, expected: bool) -> None:
    assert Settings.from_env({"AGENTEVO_LIVE_SEARCH": raw}).live_search is expected


def test_an_unknown_sandbox_is_rejected_at_startup() -> None:
    """A value the runtime would reject must not survive configuration."""
    with pytest.raises(ConfigError, match="AGENTEVO_SANDBOX"):
        Settings.from_env({"AGENTEVO_SANDBOX": "jail"})


def test_every_sandbox_this_layer_accepts_can_actually_be_built() -> None:
    """Keeps the accepted list and the run-time list from drifting apart."""
    from agentevo.sandbox import SandboxError, choose_sandbox

    for backend in ("auto", "guarded", "seatbelt", "subprocess"):
        assert choose_sandbox(backend) is not None
    with pytest.raises(SandboxError):
        choose_sandbox("jail")


def test_a_negative_or_unparseable_number_is_an_error() -> None:
    with pytest.raises(ConfigError, match="AGENTEVO_MAX_PARALLEL"):
        Settings.from_env({"AGENTEVO_MAX_PARALLEL": "-1"})
    with pytest.raises(ConfigError, match="AGENTEVO_MAX_PARALLEL"):
        Settings.from_env({"AGENTEVO_MAX_PARALLEL": "many"})


def test_an_unknown_log_level_is_a_configuration_error() -> None:
    """It used to escape as a traceback with exit code 1.

    ``log.configure`` refuses an unknown level, but it is called from inside
    the command that is starting up -- so the refusal came out as an unhandled
    exception, not as the "configuration is unreadable" code the contract
    promises. A setting that is present and wrong belongs to the configuration
    layer, which is the only place that can report it in the right vocabulary.
    """
    with pytest.raises(ConfigError, match="AGENTEVO_LOG_LEVEL"):
        Settings.from_env({"AGENTEVO_LOG_LEVEL": "bogus"})
    # Case and whitespace are still forgiving.
    assert Settings.from_env({"AGENTEVO_LOG_LEVEL": " DEBUG "}).log_level == "debug"


def test_the_config_layer_knows_the_same_levels_the_logger_does() -> None:
    """Two lists of level names would drift; this keeps them one list."""
    from agentevo.log import LEVELS as logger_levels

    for name in logger_levels:
        assert Settings.from_env({"AGENTEVO_LOG_LEVEL": name}).log_level == name


def test_the_settings_description_never_prints_the_key() -> None:
    """A diagnostics command is exactly what gets pasted into a chat."""
    settings = Settings.from_env({"DEEPSEEK_API_KEY": "sk-super-secret"})
    described = settings.describe()
    assert described["deepseek_api_key"] == "set"
    assert "sk-super-secret" not in json.dumps(described)
    assert "sk-super-secret" not in repr(settings)


def test_the_root_is_expanded_from_the_environment(tmp_path: Path) -> None:
    settings = Settings.from_env({"AGENTEVO_ROOT": str(tmp_path / "store")})
    assert settings.root == tmp_path / "store"
    assert settings.memory_root() == tmp_path / "store" / "memory"


# ---------------------------------------------------------------------------
# structured logs
# ---------------------------------------------------------------------------
def test_a_log_line_is_one_json_object() -> None:
    import io

    reset()
    buffer = io.StringIO()
    configure(level="info", stream=buffer)
    get_logger("test").info("something_happened", task_id="t1", count=3)
    payload = json.loads(buffer.getvalue().strip())
    assert payload["event"] == "something_happened"
    assert payload["level"] == "info"
    assert payload["task_id"] == "t1"
    assert payload["count"] == 3
    assert payload["at"]
    reset()


def test_the_default_level_writes_nothing_until_something_is_wrong() -> None:
    """Observability that changes the run by being switched on is not a win."""
    import io

    reset()
    buffer = io.StringIO()
    configure(stream=buffer)
    logger = get_logger("test")
    logger.debug("invisible")
    logger.info("invisible")
    assert buffer.getvalue() == ""
    logger.warning("visible")
    assert json.loads(buffer.getvalue().strip())["level"] == "warning"
    reset()


def test_an_unknown_level_is_rejected() -> None:
    with pytest.raises(UnknownLevel):
        configure(level="verbose")
    assert set(LEVELS) == {"debug", "info", "warning", "error", "critical"}


def test_logging_to_a_file_appends_one_line_per_event(tmp_path: Path) -> None:
    reset()
    path = tmp_path / "logs" / "agentevo.jsonl"
    configure(level="debug", path=path)
    logger = get_logger("test")
    logger.debug("one")
    logger.debug("two")
    lines = path.read_text().splitlines()
    assert [json.loads(line)["event"] for line in lines] == ["one", "two"]
    reset()


def test_a_logger_kept_by_a_caller_follows_a_later_reconfiguration(
    tmp_path: Path,
) -> None:
    """``configure`` mutates the shared objects instead of replacing them."""
    reset()
    logger = get_logger("kept")
    path = tmp_path / "late.jsonl"
    configure(level="info", path=path)
    logger.info("after")
    assert json.loads(path.read_text().strip())["event"] == "after"
    reset()


def test_concurrent_log_lines_stay_parseable(tmp_path: Path) -> None:
    """Two threads interleaved inside a JSON object is worse than no log."""
    from concurrent.futures import ThreadPoolExecutor

    reset()
    path = tmp_path / "logs.jsonl"
    configure(level="info", path=path)
    logger = get_logger("threads")

    def write(worker: int) -> None:
        for index in range(40):
            logger.info("tick", worker=worker, index=index)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(write, range(4)))

    lines = path.read_text().splitlines()
    assert len(lines) == 160
    assert {(json.loads(line)["worker"], json.loads(line)["index"]) for line in lines} == {
        (worker, index) for worker in range(4) for index in range(40)
    }
    reset()


# ---------------------------------------------------------------------------
# tracing
# ---------------------------------------------------------------------------
def test_spans_nest_and_report_a_parent() -> None:
    tracer = Tracer()
    with tracer.span("outer", task="t"):
        with tracer.span("inner"):
            pass
    by_name = {span.name: span for span in tracer.spans}
    assert by_name["inner"].parent == "outer"
    assert by_name["outer"].parent is None
    assert by_name["outer"].duration_sec >= by_name["inner"].duration_sec
    assert by_name["outer"].fields["task"] == "t"


def test_attribution_splits_time_by_name_largest_first() -> None:
    """The question a slow run raises is "which part", not "how long"."""
    tracer = Tracer()
    with tracer.span("model"):
        pass
    for _ in range(3):
        with tracer.span("tool:run_python"):
            pass
    order = list(tracer.attribution())
    assert order[0] == "tool:run_python"
    assert "model" in order


def test_a_span_stack_is_per_thread() -> None:
    """A shared stack would make one agent the parent of another's work."""
    import threading

    tracer = Tracer()
    parents: dict[str, str | None] = {}

    def run(name: str) -> None:
        with tracer.span(f"outer-{name}"):
            with tracer.span(f"inner-{name}"):
                pass
            parents[name] = tracer.spans[-1].parent

    threads = [threading.Thread(target=run, args=(n,)) for n in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert parents == {"a": "outer-a", "b": "outer-b"}


def test_a_scenario_records_spans_for_a_real_run(tmp_path: Path) -> None:
    scenario = build_scenario(tmp_path / "run")
    scenario.run_specs(load_dev_set()[:4], run_label="traced")
    names = {span.name for span in scenario.tracer.spans}
    assert "task" in names
    assert "model" in names
    # The whole point: the time is attributable rather than one opaque number.
    attribution = scenario.tracer.attribution()
    assert attribution["task"] >= attribution["model"]


def test_tracing_does_not_change_the_result(tmp_path: Path) -> None:
    """The hook is a hook: same outcomes with and without it."""
    specs = load_dev_set()[:6]
    traced = build_scenario(tmp_path / "traced")
    traced.run_specs(specs, run_label="r")

    untraced = build_scenario(tmp_path / "untraced")
    untraced.tracer = None
    for agent in untraced.agents.values():
        agent.tracer = None
    untraced.orchestrator.tracer = None
    untraced.run_specs(specs, run_label="r")

    assert [r.outcome for r in traced.metrics.records()] == [
        r.outcome for r in untraced.metrics.records()
    ]


# ---------------------------------------------------------------------------
# health and metrics export
# ---------------------------------------------------------------------------
def _populate(root: Path) -> None:
    memory = AgentMemory("a", root / "memory" / "a")
    memory.record_episode(
        Episode(
            episode_id="",
            agent_id="a",
            task_id="t",
            task_family="f",
            task_description="d",
            outcome="success",
            score=1.0,
            duration_sec=0.5,
        )
    )
    runs = root / "metrics" / "runs.jsonl"
    metrics = Metrics(runs)
    for index in range(4):
        metrics.record(
            RunRecord(
                task_id=f"t{index}",
                task_family="f",
                agent_id="a",
                outcome="success" if index < 3 else "failure",
                score=1.0 if index < 3 else 0.0,
                duration_sec=1.0 + index,
                num_tool_calls=2,
                num_retries=0,
                attempt_index=1,
                memory_enabled=True,
                run_label="l",
            )
        )


def test_health_says_yes_on_a_clean_store(tmp_path: Path) -> None:
    _populate(tmp_path)
    document = health(root=tmp_path, settings=Settings.from_env({}))
    assert document["ok"] is True
    assert document["schema_version"] == SCHEMA_VERSION
    assert document["agents"][0]["episodes"] == 1
    assert all(entry["unreadable"] == 0 for entry in document["logs"])


def test_health_says_no_on_an_unreadable_log(tmp_path: Path) -> None:
    _populate(tmp_path)
    (tmp_path / "memory" / "a" / "episodes.jsonl").open("a").write("{oops\n")
    document = health(root=tmp_path, settings=Settings.from_env({}))
    assert document["ok"] is False
    damaged = [entry for entry in document["logs"] if entry["unreadable"]]
    assert len(damaged) == 1


def test_health_says_no_on_a_store_from_a_newer_build(tmp_path: Path) -> None:
    """The two kinds of damage are counted apart, and both make it unhealthy."""
    store = tmp_path / "memory" / "a"
    store.mkdir(parents=True)
    # Written raw rather than through ``append_line``: the writer stamps its own
    # version, which is the correct behaviour and would erase the future marker
    # this test is about.
    (store / "lessons.jsonl").write_text(
        json.dumps({"schema": SCHEMA_VERSION + 1, "lesson_id": "ls-0001"}) + "\n",
        encoding="utf-8",
    )
    document = health(root=tmp_path, settings=Settings.from_env({}))
    assert document["ok"] is False
    entry = next(e for e in document["logs"] if e["unsupported"])
    assert entry["version"] == SCHEMA_VERSION + 1
    assert entry["unreadable"] == 0


def test_health_includes_the_settings_but_not_the_key(tmp_path: Path) -> None:
    document = health(
        root=tmp_path, settings=Settings.from_env({"DEEPSEEK_API_KEY": "sk-nope"})
    )
    assert "sk-nope" not in json.dumps(document)
    assert document["settings"]["deepseek_api_key"] == "set"


def test_prometheus_output_is_parseable_and_names_its_labels(tmp_path: Path) -> None:
    _populate(tmp_path)
    runs = tmp_path / "metrics" / "runs.jsonl"
    text = prometheus(root=tmp_path, settings=Settings.from_env({}), runs=runs)

    samples: dict[str, float] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        name, _, value = line.rpartition(" ")
        samples[name.split("{")[0]] = float(value)

    assert samples["agentevo_runs_total"] > 0
    assert samples["agentevo_completion_rate"] == pytest.approx(0.75)
    assert samples["agentevo_memory_episodes"] == 1.0
    assert samples["agentevo_store_unreadable_lines"] == 0.0
    # Labels are present, because a metric with two labels collapsed into one
    # series is a metric that silently adds up two different things.
    assert 'run_label="l"' in text
    assert 'agent="a"' in text


def test_prometheus_escapes_label_values() -> None:
    from agentevo.export import _escape

    assert _escape('a"b\\c\nd') == 'a\\"b\\\\c\\nd'


# ---------------------------------------------------------------------------
# the command lines a supervisor calls
# ---------------------------------------------------------------------------
def _run(module: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if not k.startswith("AGENTEVO_")}
    base["PYTHONPATH"] = SRC
    base.update(env or {})
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        capture_output=True,
        text=True,
        env=base,
        check=False,
    )


def test_the_health_command_exits_zero_on_a_clean_store(tmp_path: Path) -> None:
    _populate(tmp_path)
    result = _run("agentevo.health", "--root", str(tmp_path))
    assert result.returncode == 0
    assert "ok:       yes" in result.stdout
    assert "runs:" in result.stdout


def test_the_health_command_exits_two_on_a_damaged_store(tmp_path: Path) -> None:
    _populate(tmp_path)
    (tmp_path / "memory" / "a" / "episodes.jsonl").open("a").write("{oops\n")
    assert _run("agentevo.health", "--root", str(tmp_path)).returncode == 2


def test_a_bad_setting_exits_three_not_two(tmp_path: Path) -> None:
    """Different problem, different owner: a supervisor must not page the same
    person for a typo in the environment as for a damaged store."""
    _populate(tmp_path)
    result = _run(
        "agentevo.health",
        "--root",
        str(tmp_path),
        env={"AGENTEVO_SANDBOX": "jail"},
    )
    assert result.returncode == 3
    assert "configuration error" in result.stderr


def test_a_bad_log_level_exits_three_rather_than_crashing(tmp_path: Path) -> None:
    """The exit-code contract has to cover every unusable setting, not just one."""
    _populate(tmp_path)
    result = _run(
        "agentevo.health",
        "--root",
        str(tmp_path),
        env={"AGENTEVO_LOG_LEVEL": "chatty"},
    )
    assert result.returncode == 3, result.stdout + result.stderr
    assert "configuration error" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_health_command_emits_json_and_prometheus(tmp_path: Path) -> None:
    _populate(tmp_path)
    as_json = _run("agentevo.health", "--root", str(tmp_path), "--json")
    assert json.loads(as_json.stdout)["ok"] is True
    scrape = _run("agentevo.health", "--root", str(tmp_path), "--prometheus")
    assert scrape.returncode == 0
    assert "agentevo_store_records" in scrape.stdout


@pytest.mark.parametrize("flag", [[], ["--json"], ["--prometheus"]])
def test_a_corrupt_run_log_is_reported_not_crashed(
    tmp_path: Path, flag: list[str]
) -> None:
    """A health check that dies with a traceback has told its supervisor nothing.

    ``read_records`` is deliberately strict -- a quietly shortened report is
    worse than no report -- but "strict" is about the library, and the command
    line has to turn that strictness into a code a script can act on.
    """
    _populate(tmp_path)
    runs = tmp_path / "metrics" / "runs.jsonl"
    runs.write_text('{"task_id": "t"}\n{oops\n', encoding="utf-8")
    result = _run("agentevo.health", "--root", str(tmp_path), "--runs", str(runs), *flag)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "Traceback" not in result.stderr
    assert "run log" in result.stderr


def test_a_run_log_from_a_newer_build_is_reported_not_crashed(tmp_path: Path) -> None:
    _populate(tmp_path)
    runs = tmp_path / "metrics" / "runs.jsonl"
    runs.write_text(
        json.dumps({"task_id": "t", "schema": SCHEMA_VERSION + 1}) + "\n",
        encoding="utf-8",
    )
    result = _run("agentevo.health", "--root", str(tmp_path), "--runs", str(runs))
    assert result.returncode == 2
    assert "Traceback" not in result.stderr


def test_the_doctor_reports_the_effective_configuration(tmp_path: Path) -> None:
    _populate(tmp_path)
    result = _run("agentevo.doctor", "--root", str(tmp_path), "--json")
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == SCHEMA_VERSION
    assert all("version" in entry for entry in payload["logs"])


def test_the_health_check_works_when_the_log_setting_points_at_a_directory(
    tmp_path: Path,
) -> None:
    """A log file inside a directory that does not exist yet is created."""
    _populate(tmp_path)
    target = tmp_path / "logs" / "run.jsonl"
    result = _run(
        "agentevo.health",
        "--root",
        str(tmp_path),
        "--json",
        env={"AGENTEVO_LOG_LEVEL": "info", "AGENTEVO_LOG_FILE": str(target)},
    )
    assert result.returncode == 0
    assert target.parent.exists()
