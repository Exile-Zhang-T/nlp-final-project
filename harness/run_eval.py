#!/usr/bin/env python3
"""Run the development set and write the evaluation report.

Usage
-----
::

    # single run, memory on; HKGAI using hkgai.local.json by default
    python harness/run_eval.py --out .eval-work/reports/report.md

    # ablation: same task set with memory off and on, compared side by side
    python harness/run_eval.py --ablation --out .eval-work/reports/report.md

    # use HKGAI instead of the default DeepSeek backend
    python harness/run_eval.py --backend hkgai

    # give the model room, and repeat the whole set to see the variance
    python harness/run_eval.py --ablation --max-steps 20 --repeats 3 \
        --out .eval-work/reports/report-real.md

    # a cheap, targeted experiment on just the repeated families
    python harness/run_eval.py --ablation --families house_style,team_convention

The script prints a short summary and writes a Markdown report plus the raw
per-run JSONL. Exit code is 0 whenever the run completed, even if tasks failed:
a failed task is data, not a crash.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo import Message, Metrics, RuleLLM, build_scenario, load_dev_set  # noqa: E402
from agentevo import log  # noqa: E402
from agentevo.scenario import roster_for_size  # noqa: E402
from agentevo.config import ConfigError, Settings  # noqa: E402
from agentevo.mock import make_responder, make_search_backend  # noqa: E402
from agentevo.report import write_report  # noqa: E402
from agentevo.tasks import load_task_specs  # noqa: E402


def _recover_memory_stats(work_dir: Path, *, run_label: str) -> dict:
    """Rebuild the memory section from the scenario directories on disk.

    Report *formatting* changes should not force a 35-minute re-run, so
    ``--rerender`` reads the recorded log and the persisted memory directories
    instead. Counts from repeated runs of the same arm are summed; the report
    says so when that happens.
    """
    from agentevo.memory import AgentMemory

    totals: dict[str, dict] = {}
    prefixes = {run_label, *(f"{run_label}-r{n}" for n in range(1, 21))}
    for arm in sorted(p for p in work_dir.iterdir() if p.is_dir()):
        if arm.name not in prefixes:
            continue
        for store in sorted((arm / "memory").glob("*")):
            if not store.is_dir() or store.name == "_shared":
                continue
            stats = AgentMemory(store.name, store).stats()
            entry = totals.setdefault(
                store.name,
                {
                    "agent_id": store.name,
                    "episodes": 0,
                    "lessons_active": 0,
                    "lessons_deprecated": 0,
                    "skills_total": 0,
                    "families": [],
                },
            )
            for key in ("episodes", "lessons_active", "lessons_deprecated", "skills_total"):
                entry[key] += int(stats.get(key, 0))
            families = list(entry["families"]) + list(stats.get("families", []))
            entry["families"] = sorted(set(families))
    return totals


def _llm_factory(backend: str, model: str | None = None):
    if backend == "hkgai":
        from agentevo import HKGAILLM

        return lambda name: HKGAILLM(model=model or "")
    if backend == "deepseek":
        from agentevo import DeepSeekLLM

        return lambda name: DeepSeekLLM(**({"model": model} if model else {}))
    if backend == "local":
        from agentevo import LocalLLM

        return lambda name: LocalLLM(model=model or "deepseek-flash")
    return lambda name: RuleLLM(make_responder(), name=f"mock:{name}")


def _preflight_notes(
    args, llm, *, grounded: bool = False, auto: bool = False
) -> dict[str, str]:
    """Ask the model for one t=0 operating procedure per task family."""
    specs = (
        load_task_specs(args.tasks)
        if args.tasks is not None
        else load_dev_set(args.dev_set)
    )
    if args.families:
        wanted = {part.strip() for part in args.families.split(",") if part.strip()}
        specs = [spec for spec in specs if spec.family in wanted]
    if args.limit > 0:
        specs = specs[: args.limit]
    by_family: dict[str, list] = {}
    for spec in specs:
        by_family.setdefault(spec.family, []).append(spec)
    notes: dict[str, str] = {}
    for family, family_specs in by_family.items():
        listing = "\n".join(
            f"- {spec.task_id}: {spec.description}" for spec in family_specs
        )
        if auto:
            route_prompt = (
                "Classify this task family for a planning router. "
                "'tool_sequence' means success is mostly about choosing the "
                "right tools and their order under a tight budget. "
                "'reasoning' means success needs reading/comparing multiple "
                "documents or multi-hop inference. Return JSON: "
                '{"kind": "tool_sequence"} or {"kind": "reasoning"}.\n\n'
                f"Family: {family}\nTasks:\n{listing}"
            )
            raw_route = str(
                llm.complete([Message(role="user", content=route_prompt)])
            )
            try:
                start, end = raw_route.find("{"), raw_route.rfind("}")
                kind = json.loads(raw_route[start : end + 1]).get("kind", "")
            except Exception:
                kind = ""
            print(f"preflight route [{family}]: {kind or 'unclassified'}")
            if kind != "tool_sequence":
                continue
        prompt = (
            f"You are planning a short agent run for {family} tasks before "
            "seeing any results. The agent has a two-step budget per task and "
            "these tools: read_file, write_file, list_files, task_board, "
            "ask_user, run_command, git. Prefer the shortest sequence that "
            "produces the requested artifact; do not explore with list_files "
            "when the target path is given. Write 2-3 sentences. Do not answer "
            "any task and do not invent content; give only the procedure. The "
            "procedure is shown to the agent for ONE task at a time: do not "
            "mention other task IDs or tell it to process multiple tasks.\n\n"
            f"Tasks:\n{listing}"
        )
        if grounded:
            prompt += (
                "\nTool policy: prefer list_files/read_file for workspace "
                "documents; use run_command only when the task requires "
                "executing code. Do not use run_command just to search text."
            )
        notes[family] = str(
            llm.complete([Message(role="user", content=prompt)])
        ).strip()
    return notes


def _run_once(
    work_dir: Path,
    *,
    use_memory: bool,
    run_label: str,
    backend: str,
    distill_every: int,
    limit: int = 0,
    sandbox: str = "docker",
    model: str | None = None,
    max_steps: int = 12,
    families: tuple[str, ...] = (),
    room_in_prompt: bool = True,
    inbox_in_prompt: bool = True,
    dev_set: str = "core",
    task_file: Path | None = None,
    parallel: int = 0,
    team_size: int = 0,
    fresh_workspace: bool = False,
    max_members: int | None = None,
    room_sham: bool = False,
    room_blank: bool = False,
    room_stalled: bool = False,
    room_compact: int = 0,
    system_note: str = "",
    system_notes: dict[str, str] | None = None,
    evolver_trigger_repeats: int = 3,
    evolver_llm: object | None = None,
    consolidate_lessons: bool = False,
    memory_top_k: int = 3,
):
    scenario = build_scenario(
        work_dir,
        # ``team_size=0`` keeps the shipped default roster. A number replaces it
        # with N equally capable agents, which is the only way to vary topology
        # without also varying who is able to do what.
        **({"teammates": roster_for_size(team_size)} if team_size else {}),
        # The roster cap counts the Lead, so asking for N teammates and leaving
        # the cap alone silently fails at 8. The harness knows the Lead is
        # extra; a caller should not have to.
        **(
            {"max_members": max_members or team_size + 2}
            if (max_members is not None or team_size)
            else {}
        ),
        fresh_workspace=fresh_workspace,
        room_sham=room_sham,
        room_blank=room_blank,
        room_stalled=room_stalled,
        room_compact=room_compact,
        system_note=system_note,
        system_notes=system_notes,
        evolver_trigger_repeats=evolver_trigger_repeats,
        evolver_llm=evolver_llm,
        consolidate_lessons=consolidate_lessons,
        memory_top_k=memory_top_k,
        use_memory=use_memory,
        llm_factory=_llm_factory(backend, model),
        sandbox=sandbox,
        # The step budget is a real hyper-parameter, not a detail: a budget that
        # is too tight turns the harness into a measurement of how fast the
        # model can explore, which swamps whatever the experiment is about.
        max_steps=max_steps,
        room_in_prompt=room_in_prompt,
        inbox_in_prompt=inbox_in_prompt,
        # The dev set includes retrieval tasks; the fixture backend keeps the
        # run hermetic while still exercising the real tool code path.
        with_web_tools=True,
        search=make_search_backend(),
        # The search *tool* is gated on the run opting into external data. The
        # fixture backend never touches the network, but the gate is what stops
        # an agent from reaching out on its own, so it stays explicit here.
        allow_network=True,
    )
    try:
        specs = load_task_specs(task_file) if task_file is not None else load_dev_set(dev_set)
        if families:
            wanted = set(families)
            specs = [spec for spec in specs if spec.family in wanted]
        if limit > 0:
            specs = specs[:limit]
        goal = scenario.run_specs(
            specs,
            run_label=run_label,
            goal="Complete the development task set",
            distill_every=distill_every,
            parallel=parallel,
        )
        return scenario, goal
    finally:
        scenario.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(".eval-work/reports/report.md"))
    parser.add_argument("--work-dir", type=Path, default=Path(".eval-work"))
    parser.add_argument(
        "--ablation",
        action="store_true",
        help="run twice (memory off vs on) and compare",
    )
    parser.add_argument(
        "--backend", choices=("mock", "deepseek", "hkgai", "local"),
        default="deepseek", help="model backend (default: deepseek; use mock for offline runs)",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="model name; defaults to DEEPSEEK_MODEL or HKGAI_MODEL by backend",
    )
    parser.add_argument(
        "--sandbox",
        choices=("docker", "auto", "guarded"),
        default=None,
        help=(
            "execution isolation backend for tools that run commands "
            "(default: AGENTEVO_SANDBOX, or docker)"
        ),
    )
    parser.add_argument(
        "--parallel",
        type=int,
        default=0,
        help=(
            "run this many sub-tasks at once (default 0 = sequential). This is "
            "an experimental variable, not a speed setting: it changes when "
            "memory is distilled, so results are not comparable with the "
            "sequential ones"
        ),
    )
    parser.add_argument(
        "--team-size",
        type=int,
        default=0,
        help=(
            "replace the default roster with this many equally capable agents "
            "(0 = the shipped roster). Use 1 for the single-agent baseline: the "
            "solo agent has every skill, so the only variable is how many "
            "agents there are"
        ),
    )
    parser.add_argument(
        "--no-memory",
        action="store_true",
        help=(
            "single-arm run with retrieval disabled. The topology experiment "
            "needs this: with memory on, a bigger team also has more "
            "accumulated experience, and then a difference is not attributable "
            "to the team size"
        ),
    )
    parser.add_argument(
        "--fresh-workspace",
        action="store_true",
        help=(
            "clear the agent's workspace before each sub-task. This is the "
            "control for 'the team was cheaper because each teammate had less "
            "clutter', as opposed to 'the team collaborated better'. Off by "
            "default because some families depend on persistence"
        ),
    )
    parser.add_argument(
        "--max-members",
        type=int,
        default=None,
        help=(
            "raise the roster cap (default 8 including the Lead). Needed for a "
            "team-size experiment wider than seven teammates; the cap exists so "
            "a runaway configuration cannot spawn agents forever"
        ),
    )
    parser.add_argument(
        "--system-note",
        default="",
        help="text appended to every agent's system prompt (for prompt vs guardrail experiments)",
    )
    parser.add_argument(
        "--preflight",
        action="store_true",
        help=(
            "ask the model for a 2-4 sentence operating procedure before the "
            "run, and append it as the system note. Tests whether a t=0 plan "
            "captures most of the benefit attributed to memory"
        ),
    )
    parser.add_argument(
        "--preflight-grounded",
        action="store_true",
        help=(
            "add a generic tool policy to the preflight plan: read workspace "
            "documents with list_files/read_file, not run_command"
        ),
    )
    parser.add_argument(
        "--preflight-auto",
        action="store_true",
        help=(
            "ask the model to route each family to tool_sequence or reasoning, "
            "and generate a preflight plan only for tool_sequence"
        ),
    )
    parser.add_argument(
        "--system-note-file",
        default="",
        help=(
            "read the system note from a UTF-8 text file instead of the command "
            "line. Placebo arms need a multi-line block, and quoting one through "
            "the shell is the easiest way to accidentally change its length"
        ),
    )
    parser.add_argument(
        "--compact-room",
        type=int,
        default=0,
        help=(
            "truncate each transcript line to this many characters, keeping the "
            "structure. Tests the claim that the shape does the work and the "
            "content does not"
        ),
    )
    parser.add_argument(
        "--blank-room",
        action="store_true",
        help=(
            "inject a same-length block with no structure at all -- no "
            "participants, no speaker prefixes. The strongest placebo: if "
            "completion survives this, the room was not providing coordination"
        ),
    )
    parser.add_argument(
        "--sham-room",
        action="store_true",
        help=(
            "inject a transcript of the same shape and length but no content. "
            "The placebo arm: with --no-room it lets 'the room carried "
            "information' be told apart from 'the prompt got longer'"
        ),
    )
    parser.add_argument(
        "--stalled-room",
        action="store_true",
        help=(
            "inject a same-shape, same-length transcript whose every line says "
            "'blocked; no change; waiting'. Separates the structural frame from "
            "a progress signal"
        ),
    )
    parser.add_argument(
        "--distill-every",
        type=int,
        default=1,
        help="run distillation after this many sub-tasks (0 disables it)",
    )
    parser.add_argument(
        "--distill-after-repeats",
        type=int,
        default=3,
        help=(
            "minimum episodes in a family before the evolver may create a "
            "lesson (default 3, the shipped behaviour). A four-attempt family "
            "with the default can only use its lesson on the last attempt"
        ),
    )
    parser.add_argument(
        "--consolidate-lessons",
        action="store_true",
        help=(
            "let the model distiller merge a family's paraphrases after each "
            "pass (default off; off reproduces the 76.2%% B-model result, on "
            "reproduces the 68.8%% consolidation result)"
        ),
    )
    parser.add_argument(
        "--distiller",
        choices=("heuristic", "model"),
        default="heuristic",
        help=(
            "how to turn episodes into lessons: the shipped tool-sequence "
            "template, or a model-written condition-action lesson"
        ),
    )
    parser.add_argument(
        "--memory-top-k",
        type=int,
        default=3,
        help=(
            "how many recalled lessons/skills may enter one prompt. Lowering "
            "it to 1 tests whether retrieval is being diluted by paraphrases"
        ),
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=12,
        help=(
            "tool-call budget per sub-task. The default suits the mock model; "
            "a real model exploring a cluttered workspace needs more room, and "
            "a too-tight budget silently becomes the thing being measured."
        ),
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=1,
        help=(
            "run the whole task set this many times per arm and pool the "
            "records. A single pair of runs cannot separate an effect from "
            "run-to-run variance, which is exactly how the first real-model "
            "ablation produced a spurious -22.5 point result."
        ),
    )
    parser.add_argument(
        "--families",
        default="",
        help="comma-separated family filter, e.g. house_style,team_convention",
    )
    parser.add_argument(
        "--no-room",
        action="store_true",
        help=(
            "keep the group-chat transcript out of agents' prompts. The room is "
            "a live channel that carries content between agents, so an "
            "experiment about *distilled* memory has to hold it still."
        ),
    )
    parser.add_argument(
        "--no-inbox",
        action="store_true",
        help=(
            "keep private messages out of agents' prompts. Like --no-room this "
            "holds a content channel still; unlike it, messages stay queued "
            "rather than being read, so a later run still delivers them."
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="only run the first N tasks (0 = all)",
    )
    parser.add_argument(
        "--dev-set",
        choices=("core", "hard", "all"),
        default="core",
        help=(
            "which task set to run. 'core' is the 40-task set every recorded "
            "experiment used; 'hard' is the stacked-constraint family added to "
            "give the set some headroom; 'all' is both."
        ),
    )
    parser.add_argument(
        "--tasks",
        type=Path,
        default=None,
        help=(
            "evaluate a task set from a JSON/JSONL file instead of the built-in "
            "one. The graded set is released late and edited by somebody else, so "
            "ingesting it as data beats editing tasks.py -- which is also where "
            "the answers live."
        ),
    )
    parser.add_argument(
        "--rerender",
        action="store_true",
        help=(
            "do not run anything: rebuild the report from the existing "
            "<out>.runs.jsonl and the memory directories under --work-dir"
        ),
    )
    parser.add_argument(
        "--handover",
        type=Path,
        default=None,
        help=(
            "gather every artefact the run produced into this directory, "
            "namespaced by task id, with a manifest. Per-agent workspaces are "
            "the right isolation model and a useless deliverable without it."
        ),
    )
    args = parser.parse_args(argv)
    if args.system_note_file:
        if args.system_note:
            parser.error("--system-note and --system-note-file are mutually exclusive")
        try:
            args.system_note = Path(args.system_note_file).read_text(encoding="utf-8")
        except OSError as exc:
            parser.error(f"cannot read --system-note-file {args.system_note_file!r}: {exc}")

    # The sandbox flag defaults to whatever the environment says, so a
    # deployment pins it once instead of on every command line. Resolved after
    # parsing rather than at import time so ``--help`` still works when a
    # setting is bad.
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 3
    if args.sandbox is None:
        args.sandbox = settings.sandbox
    if args.model is None:
        args.model = (
            settings.deepseek_model
            if args.backend == "deepseek"
            else settings.hkgai_model
            if args.backend == "hkgai"
            else None
        )
    log.configure_from_settings(settings)

    families = tuple(f.strip() for f in args.families.split(",") if f.strip())

    if args.rerender:
        raw = args.out.with_suffix(".runs.jsonl")
        report_metrics = Metrics.from_jsonl(raw)
        if not len(report_metrics):
            raise SystemExit(f"nothing to render: {raw} is missing or empty")
        # Logs written before `probe` existed carry no such field. The flag is a
        # property of the task definition, not of the run, so it can be lifted
        # from the current dev set without touching any recorded outcome.
        probes = {spec.task_id: spec.probe for spec in load_dev_set()}
        for record in report_metrics.records():
            if record.task_id in probes:
                record.probe = probes[record.task_id]
            # Same reasoning for the model: logs written before the field
            # existed are annotated from the flag this command was given, which
            # is why --backend has to be passed truthfully to --rerender.
            if not record.backend:
                record.backend = args.backend
        labels = sorted({record.run_label for record in report_metrics.records()})
        ablation = (
            report_metrics.compare_labels("memory-off", "memory-on")
            if {"memory-off", "memory-on"} <= set(labels)
            else None
        )
        memory_stats = _recover_memory_stats(args.work_dir, run_label="memory-on")
        path = write_report(
            args.out,
            metrics=report_metrics,
            memory_stats=memory_stats,
            ablation=ablation,
            title="Evaluation Report — Evolutionary Multi-Agent Collaboration System",
            subtitle=(
                f"Backend: `{args.backend}` · sandbox: `{args.sandbox}` · "
                f"distilled every {args.distill_every} sub-task(s)"
            ),
        )
        print(f"re-rendered {len(report_metrics)} run(s) into {path}")
        return 0

    # Name the raw log after the report so two runs into the same directory do
    # not append into one another's evidence file.
    report_metrics = Metrics(args.out.with_suffix(".runs.jsonl"), reset=True)
    memory_stats: dict = {}
    ablation: dict | None = None
    evolver_llm = (
        _llm_factory(args.backend, args.model)("evolver")
        if args.distiller == "model"
        else None
    )
    preflight_notes: dict[str, str] = {}
    if args.preflight:
        planner = _llm_factory(args.backend, args.model)("planner")
        preflight_notes = _preflight_notes(
            args,
            planner,
            grounded=args.preflight_grounded,
            auto=args.preflight_auto,
        )
        for family, note in preflight_notes.items():
            print(f"preflight note [{family}]:\n{note}\n")

    if args.ablation:
        off_rates: list[float] = []
        on_rates: list[float] = []
        for repeat in range(1, args.repeats + 1):
            suffix = "" if args.repeats == 1 else f"-r{repeat}"
            off_scenario, off_goal = _run_once(
                args.work_dir / f"memory-off{suffix}",
                use_memory=False,
                run_label="memory-off",
                backend=args.backend,
                distill_every=0,  # nothing to retrieve, so do not distil either
                limit=args.limit,
                sandbox=args.sandbox,
                model=args.model,
                max_steps=args.max_steps,
                room_in_prompt=not args.no_room,
                inbox_in_prompt=not args.no_inbox,
                families=families,
                dev_set=args.dev_set,
                task_file=args.tasks,
                team_size=args.team_size,
                fresh_workspace=args.fresh_workspace,
                max_members=args.max_members,
                room_sham=args.sham_room,
                room_blank=args.blank_room,
                room_stalled=args.stalled_room,
                room_compact=args.compact_room,
                system_note=args.system_note,
                system_notes=preflight_notes,
                evolver_trigger_repeats=args.distill_after_repeats,
                evolver_llm=evolver_llm,
                consolidate_lessons=args.consolidate_lessons,
                memory_top_k=args.memory_top_k,
                parallel=args.parallel,
            )
            on_scenario, on_goal = _run_once(
                args.work_dir / f"memory-on{suffix}",
                use_memory=True,
                run_label="memory-on",
                backend=args.backend,
                distill_every=args.distill_every,
                limit=args.limit,
                sandbox=args.sandbox,
                model=args.model,
                max_steps=args.max_steps,
                room_in_prompt=not args.no_room,
                inbox_in_prompt=not args.no_inbox,
                families=families,
                dev_set=args.dev_set,
                task_file=args.tasks,
                team_size=args.team_size,
                fresh_workspace=args.fresh_workspace,
                max_members=args.max_members,
                room_sham=args.sham_room,
                room_blank=args.blank_room,
                room_stalled=args.stalled_room,
                room_compact=args.compact_room,
                system_note=args.system_note,
                system_notes=preflight_notes,
                evolver_trigger_repeats=args.distill_after_repeats,
                evolver_llm=evolver_llm,
                consolidate_lessons=args.consolidate_lessons,
                memory_top_k=args.memory_top_k,
                parallel=args.parallel,
            )
            report_metrics.extend(off_scenario.metrics.records())
            report_metrics.extend(on_scenario.metrics.records())
            memory_stats = on_scenario.memory_stats()
            if args.handover is not None:
                gathered = on_scenario.collect_outputs(
                    args.handover / f"memory-on{suffix}"
                )
                print(
                    f"handover: {gathered.count} artefact(s) -> "
                    f"{args.handover / f'memory-on{suffix}'}"
                )
            off_rates.append(off_goal.completion_rate)
            on_rates.append(on_goal.completion_rate)
            print(
                f"repeat {repeat}/{args.repeats}: "
                f"OFF {off_goal.completion_rate:.1%}  ON {on_goal.completion_rate:.1%}"
            )

        ablation = report_metrics.compare_labels("memory-off", "memory-on")

        pooled = report_metrics.by_label()
        print(
            f"pooled memory OFF: completion "
            f"{pooled['memory-off'].completion_rate:.1%} "
            f"({pooled['memory-off'].runs} runs)"
        )
        print(
            f"pooled memory ON : completion "
            f"{pooled['memory-on'].completion_rate:.1%} "
            f"({pooled['memory-on'].runs} runs, "
            f"recall on {pooled['memory-on'].runs_with_recall})"
        )
        if args.repeats > 1:
            print(f"per-repeat OFF completion: {[f'{r:.1%}' for r in off_rates]}")
            print(f"per-repeat ON  completion: {[f'{r:.1%}' for r in on_rates]}")
        print(
            f"delta     : {ablation['delta_completion_rate']:+.4f} completion, "
            f"{ablation['delta_mean_duration_sec']:+.4f}s duration"
        )
    else:
        # Repeats matter here too. A single pass over six tasks says nothing
        # about a pass *rate*, which is exactly what calibrating a task set
        # needs, so the same flag applies to the single-arm run.
        rates: list[float] = []
        for repeat in range(1, args.repeats + 1):
            suffix = "" if args.repeats == 1 else f"-r{repeat}"
            scenario, goal = _run_once(
                args.work_dir / f"{'memory-off' if args.no_memory else 'memory-on'}{suffix}",
                use_memory=not args.no_memory,
                run_label="memory-off" if args.no_memory else "memory-on",
                backend=args.backend,
                distill_every=args.distill_every,
                limit=args.limit,
                sandbox=args.sandbox,
                model=args.model,
                max_steps=args.max_steps,
                families=families,
                room_in_prompt=not args.no_room,
                inbox_in_prompt=not args.no_inbox,
                dev_set=args.dev_set,
                task_file=args.tasks,
                team_size=args.team_size,
                fresh_workspace=args.fresh_workspace,
                max_members=args.max_members,
                room_sham=args.sham_room,
                room_blank=args.blank_room,
                room_stalled=args.stalled_room,
                room_compact=args.compact_room,
                system_note=args.system_note,
                system_notes=preflight_notes,
                evolver_trigger_repeats=args.distill_after_repeats,
                evolver_llm=evolver_llm,
                consolidate_lessons=args.consolidate_lessons,
                memory_top_k=args.memory_top_k,
                parallel=args.parallel,
            )
            report_metrics.extend(scenario.metrics.records())
            memory_stats = scenario.memory_stats()
            if args.handover is not None:
                gathered = scenario.collect_outputs(args.handover / f"memory-on{suffix}")
                print(
                    f"handover: {gathered.count} artefact(s) -> "
                    f"{args.handover / f'memory-on{suffix}'}"
                )
            rates.append(goal.completion_rate)
            print(
                f"repeat {repeat}/{args.repeats}: completion "
                f"{goal.completion_rate:.1%} ({goal.outcome})"
            )
        if args.repeats > 1:
            pooled = report_metrics.overall()
            print(
                f"pooled: {pooled.completion_rate:.1%} over {pooled.runs} runs "
                f"(per repeat {[f'{r:.0%}' for r in rates]})"
            )

    report_path = write_report(
        args.out,
        metrics=report_metrics,
        memory_stats=memory_stats,
        ablation=ablation,
        title="Evaluation Report — Evolutionary Multi-Agent Collaboration System",
        subtitle=(
            f"Backend: `{args.backend}` · sandbox: `{args.sandbox}` · "
            f"distilled every {args.distill_every} sub-task(s)"
        ),
    )

    overall = report_metrics.overall()
    print(
        f"runs={overall.runs} completion={overall.completion_rate:.1%} "
        f"mean_time={overall.mean_duration_sec:.4f}s"
    )
    print(f"report written to {report_path}")
    print(f"raw runs       at {report_metrics.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
