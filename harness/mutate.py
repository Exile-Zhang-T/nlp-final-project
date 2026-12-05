#!/usr/bin/env python3
"""Mutation testing: do the tests actually catch anything?

A green suite proves the tests pass, not that they would fail if the code were
wrong. Mutation testing answers that directly: introduce a small, deliberate
defect, run the suite, and check that something goes red. A mutation that
*survives* is a hole in the suite, and the hole is named.

Usage::

    python harness/mutate.py                 # every mutation
    python harness/mutate.py -k weight       # only mutations matching a name
    python harness/mutate.py --out .eval-work/reports/mutation-report.md

The working tree is never touched. Each mutation is applied inside a throwaway
copy of ``src/`` and ``tests/``, so the suite under test is the mutated one and
the repository stays exactly as it was.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Mutation:
    """One deliberate defect, expressed as a text substitution."""

    name: str
    path: str
    old: str
    new: str
    breaks: str


# Each entry targets a piece of behaviour a reader would be surprised to find
# untested. The `breaks` line is what a surviving mutation would mean.
MUTATIONS: tuple[Mutation, ...] = (
    Mutation(
        name="workspace-escape-guard",
        path="src/agentevo/workspace.py",
        old="""        except ValueError:
            return False
        return True""",
        new="""        except ValueError:
            return True
        return True""",
        breaks="`..` and symlink escapes stop being rejected (requirement 2.2)",
    ),
    Mutation(
        name="task-board-cas",
        path="src/agentevo/team.py",
        old="        if task.revision != expected_revision:",
        new="        if False:",
        breaks="a stale revision silently overwrites a peer's update",
    ),
    Mutation(
        name="task-board-cross-process-reload",
        path="src/agentevo/team.py",
        # The commit path now *tails* the log rather than rebuilding, so the
        # mutation has to remove the tailing step: without it the revision check
        # is decided against a projection that is behind the file.
        old="""        with self._exclusive():
            self._follow()
            task = self.get_task(task_id)""",
        new="""        with self._exclusive():
            task = self.get_task(task_id)""",
        breaks=(
            "the compare-and-set is decided on a stale projection, so every "
            "process believes it claimed the same task"
        ),
    ),
    Mutation(
        name="lesson-weight-formula",
        path="src/agentevo/memory.py",
        old="    return (success_count + 1) / (used_count + 2)",
        new="    return (success_count + 1) / (used_count + 1)",
        breaks="the smoothing that keeps pruning sane is no longer the documented one",
    ),
    Mutation(
        name="private-message-becomes-a-broadcast",
        path="src/agentevo/tools.py",
        old='        if target in {"team", "room", "*"}:',
        new="        if True:",
        breaks="POST_MESSAGE WITH A MEMBER NAME LEAKS TO EVERYONE (requirement 2.1)",
    ),
    Mutation(
        name="mailbox-cap",
        path="src/agentevo/team.py",
        old="        if len(unread) >= self.max_pending_per_member:",
        new="        if False:",
        breaks="a runaway sender can fill a peer's mailbox without limit",
    ),
    Mutation(
        name="sandbox-executable-allowlist",
        path="src/agentevo/sandbox.py",
        # The anchor has to include the call below it: both the subprocess and
        # the Seatbelt backend contain the guard, and only the subprocess one
        # is followed by `_run_with_timeout(argv, ...)` rather than `(full, ...)`.
        old="""        if self.executable_allowlist and program not in self.executable_allowlist:
            raise SandboxError(
                f"{program!r} is not on this sandbox's executable allowlist: "
                f"{sorted(self.executable_allowlist)}"
            )

        exit_code, out, err, duration, timed_out = _run_with_timeout(
            argv, cwd=root, env=_scrub_env(env, home=root), timeout=timeout
        )""",
        new="""        if False:
            raise SandboxError(
                f"{program!r} is not on this sandbox's executable allowlist: "
                f"{sorted(self.executable_allowlist)}"
            )

        exit_code, out, err, duration, timed_out = _run_with_timeout(
            argv, cwd=root, env=_scrub_env(env, home=root), timeout=timeout
        )""",
        breaks="the subprocess backend runs any executable it is handed",
    ),
    Mutation(
        name="approval-gate",
        path="src/agentevo/hitl.py",
        old="""        if action and action in self.critical_actions:
            return True, f"{tool_name} {action} is irreversible or outward-facing\"""",
        new="""        if False:
            return True, f"{tool_name} {action} is irreversible or outward-facing\"""",
        breaks="irreversible actions run without asking the human",
    ),
    Mutation(
        name="approval-shell-patterns",
        path="src/agentevo/hitl.py",
        old="""            for pattern in self.irreversible_commands:
                if re.search(pattern, command):""",
        new="""            for pattern in self.irreversible_commands:
                if False:""",
        breaks=(
            "rm -rf and sudo go through the sandbox with no human approval, "
            "which is the hole the pattern list was added to close"
        ),
    ),
    Mutation(
        name="step-budget-bound",
        path="src/agentevo/budgets.py",
        old="        steps_spent = turns >= self.steps",
        new="        steps_spent = turns >= self.steps * 100",
        breaks="the step budget stops bounding a run",
    ),
    Mutation(
        name="stuck-guard-removed",
        path="src/agentevo/agent.py",
        old="                stuck = _repeat_failure(failure_counts, action, invocation)",
        new="                stuck = None",
        breaks=(
            "the loop never notices an identical call failing over and over, "
            "which is the round-4 budget-burn failure mode"
        ),
    ),
    # The harder class: tuning constants that the documentation quotes. A
    # survivor here means the report cites a number that nothing pins down.
    Mutation(
        name="tuning-top-k",
        path="src/agentevo/memory.py",
        old="DEFAULT_TOP_K = 3",
        new="DEFAULT_TOP_K = 2",
        breaks="retrieval offers fewer items than the documented default",
    ),
    Mutation(
        name="tuning-prune-min-uses",
        path="src/agentevo/memory.py",
        old="MIN_USES_FOR_PRUNE = 5",
        new="MIN_USES_FOR_PRUNE = 500",
        breaks="bad advice is effectively never retired",
    ),
    Mutation(
        name="adaptive-retirement-floor",
        path="src/agentevo/memory.py",
        old="        return max(MIN_USABLE_SAMPLE, min(MIN_USES_FOR_PRUNE, attempts))",
        new="        return MIN_USES_FOR_PRUNE",
        breaks=(
            "the retirement rule becomes unreachable again for any family "
            "attempted fewer than five times"
        ),
    ),
    Mutation(
        name="routing-always-first-match",
        path="src/agentevo/orchestrator.py",
        old="""                taken = self._assignments.get(step.required_skill, 0)
                self._assignments[step.required_skill] = taken + 1
                return matches[taken % len(matches)].name""",
        new="                return matches[0].name",
        breaks=(
            "an agent added to the team is never used, so team size stops "
            "being a variable the scaling experiment can move"
        ),
    ),
    Mutation(
        name="routing-ignores-the-record",
        path="src/agentevo/orchestrator.py",
        old="""                best = self._best_record(matches, step.required_skill)
                if best is not None:
                    return best""",
        new="                best = None",
        breaks=(
            "memory stops informing who does the work, so an agent that keeps "
            "failing a family keeps being handed it"
        ),
    ),
    Mutation(
        name="tuning-retrieval-weight-floor",
        path="src/agentevo/memory.py",
        old="MIN_RETRIEVAL_WEIGHT = 0.4",
        new="MIN_RETRIEVAL_WEIGHT = 0.0",
        breaks="deprecated-by-weight lessons are still offered to the model",
    ),
    Mutation(
        name="tuning-distillation-trigger",
        path="src/agentevo/evolution.py",
        old="def distill(self, task_family: str) -> DistillOutcome:",
        new=(
            "def distill(self, task_family: str) -> DistillOutcome:\n"
            "        self.trigger_repeats = max(self.trigger_repeats, 999)"
        ),
        breaks="distillation waits so long it never runs, so nothing is ever learned",
    ),
    Mutation(
        name="seatbelt-deny-rule-dropped",
        path="src/agentevo/sandbox.py",
        old="""            rules.append(
                f"(deny file-read* file-write* (subpath {_seatbelt_quote(resolved)}))"
            )""",
        new="            pass",
        breaks=(
            "the DEFAULT backend stops hiding the repository, so the escape that "
            "prompted it comes back"
        ),
    ),
    Mutation(
        name="handover-forgets-vanished-artefacts",
        path="src/agentevo/handover.py",
        old="        if not self.collected and not self.missing:",
        new="        if not self.collected:",
        breaks=(
            "a run where every artefact was deleted reports 'nothing was "
            "produced', which is the distinction the manifest exists to keep"
        ),
    ),
    Mutation(
        name="search-parser-attribute-shape",
        path="src/agentevo/tools.py",
        old=r'''    _ROW = re.compile(
        r"<a\b(?=[^>]*\bclass=['\"]result-link['\"])"
        r"[^>]*?\bhref=['\"](?P<url>[^'\"]+)['\"][^>]*>(?P<title>.*?)</a>",
        re.S | re.I,
    )''',
        new=r'''    _ROW = re.compile(
        r'<a[^>]+class="result-link"[^>]*href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>',
        re.S | re.I,
    )''',
        breaks=(
            "the parser stops matching the markup the live endpoint serves, so "
            "every real query silently returns no results again"
        ),
    ),
    Mutation(
        name="approval-gate-fails-open",
        path="src/agentevo/agent.py",
        old="        if needs_approval:",
        new="        if needs_approval and not self.approval.exhausted(questions_asked):",
        breaks=(
            "once the question budget is spent the approval step is skipped and "
            "an irreversible command runs with no human in the loop"
        ),
    ),
    Mutation(
        name="message-id-allocated-outside-the-lock",
        path="src/agentevo/team.py",
        old="            self._message_seq += 1",
        new="            self._message_seq = 1",
        breaks=(
            "every concurrent sender produces msg-0001, so the replay collapses "
            "distinct messages into one and the payloads are lost"
        ),
    ),
    Mutation(
        name="task-id-allocated-outside-the-lock",
        path="src/agentevo/team.py",
        old="            self._task_seq += 1",
        new="            self._task_seq = 1",
        breaks=(
            "every concurrent creator produces task-1, so distinct tasks "
            "collapse into one"
        ),
    ),
    Mutation(
        name="seatbelt-denies-only-when-nested",
        path="src/agentevo/sandbox.py",
        old="            rules.append(\n",
        new=(
            "            if root.is_relative_to(resolved):\n"
            "                rules.append(\n"
        ),
        breaks=(
            "the profile is empty again for a workspace in a temp directory -- "
            "the demo and every pytest run -- so the blacklist stops existing"
        ),
    ),
    Mutation(
        name="workspace-hardlink-guard",
        path="src/agentevo/workspace.py",
        old="        if links > 1:\n",
        new="        if links > 1 and False:\n",
        breaks=(
            "a hard link planted with run_command is read straight through the "
            "file tools again, which is the answer-key escape in one step"
        ),
    ),
    Mutation(
        name="mcp-agent-id-traversal",
        path="src/agentevo/mcp_server.py",
        old="            self._cache[key] = AgentMemory(key, self._store_path(key))",
        new="            self._cache[key] = AgentMemory(key, self.root / key)",
        breaks=(
            "an MCP client can name ../another-agent and read a peer's memory, "
            "or an absolute path and write a store anywhere on the host"
        ),
    ),
    Mutation(
        name="memory-lesson-id-outside-the-lock",
        path="src/agentevo/memory.py",
        old="            self._lesson_seq += 1",
        new="            self._lesson_seq = 1",
        breaks=(
            "two processes over one store both produce ls-0001, so a lesson is "
            "dropped at replay and feedback lands on the wrong statement"
        ),
    ),
    Mutation(
        name="docker-timeout-leaves-the-container-running",
        path="src/agentevo/sandbox.py",
        old="            on_timeout=lambda: self._kill_container(name),",
        new="            on_timeout=None,",
        breaks=(
            "a timed-out command keeps running inside the container and keeps "
            "writing to the mounted workspace after the call returned"
        ),
    ),
    Mutation(
        name="ask-user-invents-a-human",
        path="src/agentevo/tools.py",
        old="        if policy.needs_human and not ctx.human_available:",
        new="        if False:",
        breaks=(
            "an unattended ask_user reports ok with a canned 'human answered' "
            "line, and the run counts a consultation that never happened"
        ),
    ),
    Mutation(
        name="report-timing-caveat-on-duration",
        path="src/agentevo/report.py",
        old="    if overall.runs and mock_runs == overall.runs:\n",
        new=(
            # Faithful to the original bug: the caveat keyed on the clock, so a
            # mock report whose real subprocesses push the mean above a
            # millisecond lost it. Guarding only the first branch was not a
            # faithful mutation -- the `elif mock_runs:` branch still emitted a
            # caveat, so it survived for the wrong reason.
            "    mock_runs = 0 if overall.mean_duration_sec >= 0.001 else mock_runs\n"
            "    if overall.runs and mock_runs == overall.runs:\n"
        ),
        breaks=(
            "a mock report that really spawned processes loses its timing "
            "caveat, which is exactly when the caveat is needed"
        ),
    ),
    Mutation(
        name="bridge-credits-a-skill-through-the-lesson-counter",
        path="src/agentevo/bridge.py",
        old='            if str(entry.get("kind")) == "skill":\n',
        new="            if False:\n",
        breaks=(
            "a recalled skill is credited through the lesson API, which raises "
            "UnknownLesson -- the crash an end-to-end dsh session found"
        ),
    ),
    Mutation(
        name="bridge-credits-on-retrieval",
        path="src/agentevo/bridge.py",
        old="    recalled = memory.retrieve(query, k=k, task_family=family or None)\n",
        new=(
            "    recalled = memory.retrieve(query, k=k, task_family=family or None)\n"
            "    for _item in recalled:\n"
            "        memory.record_feedback(_item.ref_id, success=True, store=_item.store)\n"
        ),
        breaks=(
            "retrieval claims success for advice it only offered, which makes "
            "every lesson look good forever and leaves pruning nothing to act on"
        ),
    ),
    # --- the journal: durability and corruption tolerance ------------------
    Mutation(
        name="journal-skips-fsync",
        path="src/agentevo/journal.py",
        old="            if fsync:\n                os.fsync(handle.fileno())",
        new="            if False:\n                os.fsync(handle.fileno())",
        breaks=(
            "a completed append stays in the page cache, so a machine crash "
            "loses records the caller was told were written"
        ),
    ),
    Mutation(
        name="journal-does-not-heal-a-torn-tail",
        path="src/agentevo/journal.py",
        old="    heal_torn_tail(path)\n",
        new="",
        breaks=(
            "the next record is concatenated onto a half-written line and both "
            "become unreadable -- measured: the store accepted an episode and "
            "still reported the old count"
        ),
    ),
    Mutation(
        name="journal-refuses-to-load-a-bad-line",
        path="src/agentevo/journal.py",
        old="                except json.JSONDecodeError as exc:\n                    self._quarantine(position - len(raw), text, exc)\n                    continue",
        new="                except json.JSONDecodeError:\n                    raise",
        breaks=(
            "one unreadable line makes the whole store unloadable, which is "
            "the failure this module exists to prevent"
        ),
    ),
    Mutation(
        name="journal-ignores-file-replacement",
        path="src/agentevo/journal.py",
        old="        if self._identity is not None and identity != self._identity:",
        new="        if False:",
        breaks=(
            "a log replaced by a repair is patched instead of rebuilt, so the "
            "projection keeps records that are no longer on disk"
        ),
    ),
    # --- the format version: additive changes must not hurt -----------------
    Mutation(
        name="schema-keeps-a-derived-field",
        path="src/agentevo/schema.py",
        old="    return {key: value for key, value in payload.items() if key not in DERIVED_FIELDS}",
        new="    return {key: value for key, value in payload.items()}",
        breaks=(
            "a stored copy of `weight` or `status` survives into the read model "
            "and quietly disagrees with the counters it was derived from"
        ),
    ),
    Mutation(
        name="schema-accepts-a-record-from-the-future",
        path="src/agentevo/schema.py",
        old="    if declared_version(payload) > SCHEMA_VERSION:\n        return None",
        new="    if False:\n        return None",
        breaks=(
            "a store written by a newer build is read as though it were this "
            "one, which is the misreading the version exists to prevent"
        ),
    ),
    Mutation(
        name="journal-does-not-stamp-the-version",
        path="src/agentevo/journal.py",
        old="    body = stamp(payload) if mark_version else payload",
        new="    body = payload",
        breaks=(
            "new records carry no version marker, so the next format change has "
            "no way to tell them apart from the ones before it"
        ),
    ),
    # --- the parallel path --------------------------------------------------
    Mutation(
        name="parallel-ignores-dependencies",
        path="src/agentevo/orchestrator.py",
        old="                    if any(dep not in done for dep in step.depends_on):\n                        continue",
        new="                    if False:\n                        continue",
        breaks=(
            "a sub-task starts before the work it depends on has finished, so "
            "the plan is decoration and the task runs on missing input"
        ),
    ),
    Mutation(
        name="parallel-gives-every-task-its-own-agent-lock",
        path="src/agentevo/orchestrator.py",
        old="                    lock = agent_locks.setdefault(agent.name, threading.Lock())",
        new="                    lock = threading.Lock()",
        breaks=(
            "one agent can be handed two sub-tasks at once, writing both into "
            "its single workspace and interleaving two histories"
        ),
    ),
    # --- operations ---------------------------------------------------------
    Mutation(
        name="config-treats-an-unreadable-flag-as-false",
        path="src/agentevo/config.py",
        old="    if value in FALSY:\n        return False\n    raise ConfigError(",
        new="    if value in FALSY or True:\n        return False\n    raise ConfigError(",
        breaks=(
            "a misspelled yes/no setting silently selects the default, which "
            "is how a live network check went unrun while the tests stayed green"
        ),
    ),
    Mutation(
        name="log-writes-every-level",
        path="src/agentevo/log.py",
        old="        if not self.enabled(level):\n            return",
        new="        if False:\n            return",
        breaks=(
            "the default configuration writes debug output for every run, so "
            "switching observability on changes the thing being observed"
        ),
    ),
    Mutation(
        name="health-ignores-records-from-a-newer-build",
        path="src/agentevo/export.py",
        old='        "ok": root.exists() and unreadable == 0 and unsupported == 0,',
        new='        "ok": root.exists() and unreadable == 0,',
        breaks=(
            "a store this build cannot fully read reports as healthy, so a "
            "health check passes on data it is silently ignoring"
        ),
    ),
    # --- the browser plugin, whose failure mode is silence ------------------
    Mutation(
        name="dsh-plugin-does-not-probe-the-host",
        path="integrations/dsh-plugin/lib/index.js",
        old="  const compat = probeHost(ctx);",
        new="  const compat = { ok: true, missing: [] };",
        breaks=(
            "a host whose API moved activates without a word, and the only "
            "symptom is a prompt section that is quietly missing"
        ),
    ),
    Mutation(
        name="dsh-plugin-registers-into-a-missing-registry",
        path="integrations/dsh-plugin/lib/index.js",
        old="  if (!toolsAvailable) {",
        new="  if (false) {",
        breaks=(
            "on a host without a tool registry the plugin throws instead of "
            "degrading, taking the whole session with it"
        ),
    ),
    # --- the board an agent can actually reach ------------------------------
    Mutation(
        name="board-claim-ignores-the-existing-owner",
        path="src/agentevo/team.py",
        old="        if task.owner is not None and task.owner != member:\n            raise TaskAlreadyClaimed(",
        new="        if False:\n            raise TaskAlreadyClaimed(",
        breaks=(
            "two agents both believe they own one task and both work on it; "
            "the board stops being a source of truth about who is doing what"
        ),
    ),
    Mutation(
        name="board-completes-work-nobody-holds",
        path="src/agentevo/team.py",
        old=(
            "            if task.owner != member:\n"
            '                holder = f"owned by {task.owner!r}" if task.owner else "unclaimed"\n'
            "                raise TaskAlreadyClaimed(\n"
            '                    f"{task_id!r} cannot be completed by {member!r}: it is {holder}"\n'
            "                )"
        ),
        new=(
            "            if task.owner is not None and task.owner != member:\n"
            '                holder = f"owned by {task.owner!r}" if task.owner else "unclaimed"\n'
            "                raise TaskAlreadyClaimed(\n"
            '                    f"{task_id!r} cannot be completed by {member!r}: it is {holder}"\n'
            "                )"
        ),
        breaks=(
            "a model can retire any unclaimed task on the queue, and the "
            "scheduler then fails to claim work that 'is already done' -- "
            "measured at 2 of 16 runs in the first real-model pilot"
        ),
    ),
    Mutation(
        name="board-release-marks-the-task-done",
        path="src/agentevo/agent.py",
        old="            if complete:\n                task = self.team.complete(",
        new="            if True:\n                task = self.team.complete(",
        breaks=(
            "giving work back is recorded as finishing it, so an unfinished "
            "task disappears from the board and nobody picks it up"
        ),
    ),
    # Deliberately NOT here: "read the attempt counter inside the worker
    # instead of carrying it from the submission". That defect is real -- it
    # was found by re-reading the code and reproduced once, where four tasks of
    # one family recorded the attempt numbers [4, 2, 1, 3] -- but whether it
    # manifests at all depends on whether a worker thread is scheduled before
    # the main loop finishes submitting. Measured: it appeared in 1 of 3
    # attempts under load and 0 of 12 when the machine was idle.
    #
    # A mutation whose manifestation is a coin flip would make this file's
    # headline number mean nothing: the same command would report "killed" or
    # "survived" for the same code. The defect is still guarded by a test that
    # asserts the strong property (each task records *its own* attempt number,
    # not merely that the numbers are {1..n}), and the technique that found it
    # -- re-reading your own diff -- is recorded in 技术报告 §20b.
    Mutation(
        name="doctor-repairs-a-log-it-cannot-read",
        path="src/agentevo/doctor.py",
        old="        if unsupported:\n            # Never rewrite a log",
        new="        if False:\n            # Never rewrite a log",
        breaks=(
            "--repair deletes the records it cannot interpret -- the newest "
            "lines in the store -- and reports the store as cleaned"
        ),
    ),
    Mutation(
        name="deploy-plist-is-not-well-formed-xml",
        path="deploy/com.agentevo.health.plist",
        old="  A periodic health check for the agentevo store.",
        new="  A periodic health check -- for the agentevo store.",
        breaks=(
            "the unit file stops being well-formed XML over an illegal comment, "
            "and `plutil -lint` accepts it anyway -- so which tool looks at the "
            "file decides whether it works"
        ),
    ),
    Mutation(
        name="deploy-timer-names-the-wrong-unit",
        path="deploy/agentevo-health.timer",
        old="Unit=agentevo-health.service",
        new="Unit=agentevo-health.servce",
        breaks=(
            "the timer activates a unit that does not exist, so the schedule "
            "silently runs nothing"
        ),
    ),
)


@dataclass
class Outcome:
    mutation: Mutation
    status: str  # killed | survived | noop | error
    detail: str = ""


def _prepare(workdir: Path) -> None:
    shutil.copytree(ROOT / "src", workdir / "src")
    shutil.copytree(ROOT / "tests", workdir / "tests")
    # The suite imports two trees, not one: the package under test (`src/`)
    # and the harness itself (`tests/test_calibrate.py` loads
    # `harness/calibrate.py` by path). A copy missing either fails at
    # *collection*, and every mutation is then reported as "killed" for a
    # reason that has nothing to do with the mutation -- which is exactly what
    # happened here until the baseline check below was added.
    shutil.copytree(ROOT / "harness", workdir / "harness")
    # The browser plugin is read by `tests/test_dsh_plugin.py`, which activates
    # the real JavaScript. It has to be in the copy for the same reason the
    # harness does -- and for the same reason, a mutation inside it has to be
    # possible, which means it has to live under the copied tree.
    shutil.copytree(ROOT / "integrations", workdir / "integrations")
    # `tests/test_deploy.py` parses the unit files by path, so `deploy/` is a
    # third tree the suite loads. This is the same trap the baseline check was
    # added for, one directory over: leave it out and every mutation is
    # "killed" by a collection error that has nothing to do with the mutation.
    shutil.copytree(ROOT / "deploy", workdir / "deploy")
    shutil.copytree(ROOT / "skills", workdir / "skills")
    shutil.copy(ROOT / "pyproject.toml", workdir / "pyproject.toml")


def check_baseline(*, timeout: float) -> str | None:
    """Run the *unmutated* copy once. Returns a complaint, or None if it passes.

    Without this the whole exercise can be silently invalid: a suite that is
    already broken (an import error, a missing file in the copy) fails under
    every mutation, and every row reads "killed" while proving nothing. A
    survived mutation is only meaningful if the starting point was green.
    """
    with tempfile.TemporaryDirectory(prefix="agentevo-baseline-") as raw:
        workdir = Path(raw)
        _prepare(workdir)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/", "-p", "no:cacheprovider", "-q"],
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return f"the unmutated suite did not finish within {timeout:.0f}s"
        if proc.returncode == 0:
            return None
        tail = "\n".join(proc.stdout.splitlines()[-12:])
        return f"the unmutated suite already fails:\n{tail}"


def run_mutation(mutation: Mutation, *, timeout: float, follow: bool) -> Outcome:
    with tempfile.TemporaryDirectory(prefix="agentevo-mut-") as raw:
        workdir = Path(raw)
        _prepare(workdir)
        target = workdir / mutation.path
        text = target.read_text(encoding="utf-8")
        if text.count(mutation.old) != 1:
            return Outcome(
                mutation,
                "noop",
                f"anchor appears {text.count(mutation.old)} times, expected exactly 1",
            )
        target.write_text(text.replace(mutation.old, mutation.new), encoding="utf-8")

        command = [sys.executable, "-m", "pytest", "tests/", "-p", "no:cacheprovider"]
        command += ["-x"] if follow else []
        try:
            proc = subprocess.run(
                command,
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return Outcome(mutation, "killed", f"timed out after {timeout:.0f}s")

        if proc.returncode == 0:
            return Outcome(mutation, "survived", "the whole suite still passed")
        first = ""
        for line in reversed(proc.stdout.splitlines()):
            if line.startswith("FAILED") or line.startswith("ERROR"):
                first = line.strip()
                break
        if not first:
            for line in proc.stdout.splitlines():
                if " failed" in line or "error" in line.lower():
                    first = line.strip()
        return Outcome(mutation, "killed", first or "suite failed")


def render(outcomes: list[Outcome]) -> str:
    killed = [o for o in outcomes if o.status == "killed"]
    survived = [o for o in outcomes if o.status == "survived"]
    broken = [o for o in outcomes if o.status in {"noop", "error"}]

    lines = [
        "# Mutation report",
        "",
        "Each row is a deliberate defect injected into a private copy of the",
        "source tree. A row that is *killed* is a behaviour the suite defends;",
        "a row that *survives* is a behaviour nothing checks.",
        "",
        f"- Mutations: {len(outcomes)}",
        f"- Killed: {len(killed)}",
        f"- Survived: {len(survived)}",
        f"- Unusable anchors: {len(broken)}",
        "",
    ]
    if len(outcomes):
        score = len(killed) / len(outcomes)
        lines += [f"Mutation score: **{score:.1%}**.", ""]

    lines += [
        "| Mutation | Target | Result | What a survivor would mean |",
        "|---|---|---|---|",
    ]
    for outcome in outcomes:
        verdict = {
            "killed": "✅ killed",
            "survived": "❌ **survived**",
            "noop": "⚠️ anchor not found",
            "error": "⚠️ error",
        }[outcome.status]
        lines.append(
            f"| `{outcome.mutation.name}` | `{outcome.mutation.path}` | {verdict} | "
            f"{outcome.mutation.breaks} |"
        )
    lines.append("")

    if survived:
        lines += [
            "## Survivors — these are the holes",
            "",
        ]
        for outcome in survived:
            lines += [
                f"**`{outcome.mutation.name}`** survived. {outcome.mutation.breaks}.",
                "",
                "```diff",
                f"--- {outcome.mutation.path}",
                *[f"- {line}" for line in outcome.mutation.old.splitlines()],
                *[f"+ {line}" for line in outcome.mutation.new.splitlines()],
                "```",
                "",
                "No test failed, so nothing in the suite depends on this"
                " behaviour. Either add a test or record why it does not matter.",
                "",
            ]
    else:
        lines += [
            "## Survivors",
            "",
            "None. Every deliberate defect was caught by at least one test.",
            "",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-k", "--filter", default="", help="substring filter on the name")
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds per mutation")
    parser.add_argument(
        "--no-fail-fast",
        action="store_true",
        help="run every test even after the first failure (slower, better detail)",
    )
    parser.add_argument("--out", type=Path, default=None, help="write a Markdown report")
    args = parser.parse_args(argv)

    selected = [m for m in MUTATIONS if args.filter in m.name]
    if not selected:
        print(f"no mutations match {args.filter!r}", file=sys.stderr)
        return 2

    print("baseline (unmutated copy) ... ", end="", flush=True)
    complaint = check_baseline(timeout=args.timeout)
    if complaint is not None:
        print("FAILED")
        print(f"  {complaint}", file=sys.stderr)
        print(
            "  Refusing to run: every mutation would be counted as 'killed' by a "
            "suite that is already red.",
            file=sys.stderr,
        )
        return 2
    print("green")

    outcomes: list[Outcome] = []
    for mutation in selected:
        print(f"mutating {mutation.name} ... ", end="", flush=True)
        outcome = run_mutation(
            mutation, timeout=args.timeout, follow=not args.no_fail_fast
        )
        outcomes.append(outcome)
        print(outcome.status, flush=True)
        if outcome.status == "survived":
            print(f"    SURVIVED: {mutation.breaks}")

    killed = sum(1 for o in outcomes if o.status == "killed")
    print()
    print(f"killed {killed}/{len(outcomes)} mutations")
    survived = [o.mutation.name for o in outcomes if o.status == "survived"]
    if survived:
        print(f"survivors: {', '.join(survived)}")

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render(outcomes), encoding="utf-8")
        print(f"report written to {args.out}")
    return 0 if killed == len(outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
