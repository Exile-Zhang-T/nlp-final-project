#!/usr/bin/env python3
"""Run the development set and write the evaluation report.

Usage
-----
::

    # single run, memory on
    python harness/run_eval.py --out docs/report.md

    # ablation: same task set with memory off and on, compared side by side
    python harness/run_eval.py --ablation --out docs/report.md

    # use the real DeepSeek backend instead of the deterministic mock
    DEEPSEEK_API_KEY=... python harness/run_eval.py --backend deepseek

The script prints a short summary and writes a Markdown report plus the raw
per-run JSONL. Exit code is 0 whenever the run completed, even if tasks failed:
a failed task is data, not a crash.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentevo import Metrics, RuleLLM, build_scenario, load_dev_set  # noqa: E402
from agentevo.mock import make_responder, make_search_backend  # noqa: E402
from agentevo.report import write_report  # noqa: E402


def _llm_factory(backend: str, model: str):
    if backend == "deepseek":
        from agentevo import DeepSeekLLM

        return lambda name: DeepSeekLLM(model=model)
    return lambda name: RuleLLM(make_responder(), name=f"mock:{name}")


def _run_once(
    work_dir: Path,
    *,
    use_memory: bool,
    run_label: str,
    backend: str,
    distill_every: int,
    limit: int = 0,
    sandbox: str = "subprocess",
    model: str = "deepseek-flash",
):
    scenario = build_scenario(
        work_dir,
        use_memory=use_memory,
        llm_factory=_llm_factory(backend, model),
        sandbox=sandbox,
        # The dev set includes retrieval tasks; the fixture backend keeps the
        # run hermetic while still exercising the real tool code path.
        with_web_tools=True,
        search=make_search_backend(),
        # The search *tool* is gated on the run opting into external data. The
        # fixture backend never touches the network, but the gate is what stops
        # an agent from reaching out on its own, so it stays explicit here.
        allow_network=True,
    )
    specs = load_dev_set()
    if limit > 0:
        specs = specs[:limit]
    goal = scenario.run_specs(
        specs,
        run_label=run_label,
        goal="Complete the development task set",
        distill_every=distill_every,
    )
    return scenario, goal


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("docs/report.md"))
    parser.add_argument("--work-dir", type=Path, default=Path(".eval-work"))
    parser.add_argument(
        "--ablation",
        action="store_true",
        help="run twice (memory off vs on) and compare",
    )
    parser.add_argument("--backend", choices=("mock", "deepseek"), default="mock")
    parser.add_argument(
        "--model",
        default="deepseek-flash",
        help="model name for the deepseek backend (account-specific)",
    )
    parser.add_argument(
        "--sandbox",
        choices=("subprocess", "docker", "auto"),
        default="subprocess",
        help="execution isolation backend for tools that run commands",
    )
    parser.add_argument(
        "--distill-every",
        type=int,
        default=1,
        help="run distillation after this many sub-tasks (0 disables it)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="only run the first N tasks (0 = all)",
    )
    args = parser.parse_args(argv)

    # Name the raw log after the report so two runs into the same directory do
    # not append into one another's evidence file.
    report_metrics = Metrics(args.out.with_suffix(".runs.jsonl"), reset=True)
    memory_stats: dict = {}
    ablation: dict | None = None

    if args.ablation:
        off_scenario, off_goal = _run_once(
            args.work_dir / "memory-off",
            use_memory=False,
            run_label="memory-off",
            backend=args.backend,
            distill_every=0,  # nothing to retrieve, so do not distil either
            limit=args.limit,
            sandbox=args.sandbox,
            model=args.model,
        )
        on_scenario, on_goal = _run_once(
            args.work_dir / "memory-on",
            use_memory=True,
            run_label="memory-on",
            backend=args.backend,
            distill_every=args.distill_every,
            limit=args.limit,
            sandbox=args.sandbox,
            model=args.model,
        )
        report_metrics.extend(off_scenario.metrics.records())
        report_metrics.extend(on_scenario.metrics.records())
        memory_stats = on_scenario.memory_stats()
        ablation = report_metrics.compare_labels("memory-off", "memory-on")

        print(f"memory OFF: completion {off_goal.completion_rate:.1%}")
        print(f"memory ON : completion {on_goal.completion_rate:.1%}")
        print(
            f"delta     : {ablation['delta_completion_rate']:+.4f} completion, "
            f"{ablation['delta_mean_duration_sec']:+.4f}s duration"
        )
    else:
        scenario, goal = _run_once(
            args.work_dir / "memory-on",
            use_memory=True,
            run_label="memory-on",
            backend=args.backend,
            distill_every=args.distill_every,
            limit=args.limit,
            sandbox=args.sandbox,
            model=args.model,
        )
        report_metrics.extend(scenario.metrics.records())
        memory_stats = scenario.memory_stats()
        print(f"completion rate: {goal.completion_rate:.1%} ({goal.outcome})")

    report_path = write_report(
        args.out,
        metrics=report_metrics,
        memory_stats=memory_stats,
        ablation=ablation,
        title="Evaluation Report — Evolutionary Multi-Agent Collaboration System",
        subtitle=f"Backend: `{args.backend}` · distilled every {args.distill_every} sub-task(s)",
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
