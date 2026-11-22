#!/usr/bin/env python3
"""Validate canonical skills and generate human-reviewed merge proposals."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentevo.memory import _cosine_scores  # noqa: E402
from agentevo.skill_registry import (  # noqa: E402
    RegistryError,
    SkillSnapshot,
    load_registry,
    read_registry_files,
)


_ACCEPTED_IMPROVEMENTS = {
    "steps",
    "context",
    "failure_coverage",
    "safety",
    "applicability",
}


def _document(skill):
    return (
        f"{skill.summary}\n{skill.body}\n"
        + "\n".join([*skill.applies_when, *skill.does_not_apply_when])
    )


def find_duplicate_groups(snapshot: SkillSnapshot, threshold=0.65):
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not 0 <= threshold <= 1
    ):
        raise ValueError("threshold must be between 0 and 1")
    skills = [skill for skill in snapshot.skills if skill.status == "active"]
    parent = {skill.id: skill.id for skill in skills}

    def root(ident):
        while parent[ident] != ident:
            parent[ident] = parent[parent[ident]]
            ident = parent[ident]
        return ident

    def union(left, right):
        a, b = root(left), root(right)
        if a == b:
            return
        if a < b:
            parent[b] = a
        else:
            parent[a] = b

    for index, left in enumerate(skills):
        for right in skills[index + 1:]:
            if not set(left.task_families) & set(right.task_families):
                continue
            score = _cosine_scores(
                _document(left), [_document(right)]
            )[0]
            if score >= threshold:
                union(left.id, right.id)

    groups = {}
    for skill in skills:
        groups.setdefault(root(skill.id), []).append(skill.id)
    return sorted(
        [
            sorted(group)
            for group in groups.values()
            if len(group) > 1
        ]
    )


def validate_merge(snapshot: SkillSnapshot, merged):
    sources = tuple(merged.manifest["provenance"]["source_skills"])
    if len(sources) < 2 or len(set(sources)) != len(sources):
        raise RegistryError("merge must name at least two distinct source skills")
    existing = {skill.id for skill in snapshot.skills}
    missing = sorted(set(sources) - existing)
    if missing:
        raise RegistryError(f"unknown merge source skills: {missing}")
    if merged.id in existing and merged.id not in sources:
        raise RegistryError(f"merged skill id collides: {merged.id}")
    if merged.id in sources:
        raise RegistryError("merged skill requires a new non-source id")

    required_cases = {
        case["id"]
        for skill in snapshot.skills
        if skill.id in sources
        for case in skill.eval_cases
    }
    merged_cases = {case["id"] for case in merged.eval_cases}
    missing_cases = sorted(required_cases - merged_cases)
    if missing_cases:
        raise RegistryError(
            f"merged skill is missing source evaluation cases: {missing_cases}"
        )

    improvements = merged.manifest.get("improvements", [])
    if not improvements:
        raise RegistryError(
            "merged skill requires at least one declared improvement"
        )
    invalid = [
        item.get("category")
        for item in improvements
        if item.get("category") not in _ACCEPTED_IMPROVEMENTS
        or not item.get("evidence")
    ]
    if invalid:
        raise RegistryError(f"invalid merge improvements: {invalid}")
    return ["Prepared merge for human review"]


def render_merge_draft(snapshot: SkillSnapshot, skill_ids):
    if not isinstance(skill_ids, (list, tuple)):
        raise ValueError("skill_ids must be a sequence")
    selected = sorted(str(item) for item in skill_ids)
    if len(selected) < 2 or len(set(selected)) != len(selected):
        raise ValueError("choose at least two distinct skills")
    by_id = {skill.id: skill for skill in snapshot.skills}
    missing = [ident for ident in selected if ident not in by_id]
    if missing:
        raise RegistryError(f"unknown skills: {missing}")
    sources = [by_id[ident] for ident in selected]

    digest = hashlib.sha256(
        "\n".join(selected).encode("utf-8")
    ).hexdigest()[:10]
    merged_id = f"merged-{digest}"
    owners = sorted({owner for skill in sources for owner in skill.owners})
    families = sorted({
        family for skill in sources for family in skill.task_families
    })
    tools = sorted(
        set.intersection(*(set(skill.tools) for skill in sources))
    )
    applies = sorted({
        item for skill in sources for item in skill.applies_when
    })
    excludes = sorted({
        item for skill in sources for item in skill.does_not_apply_when
    })
    manifest = {
        "schema_version": 1,
        "id": merged_id,
        "name": "Merged capability draft",
        "version": "0.1.0",
        "status": "draft",
        "summary": (
            "Candidate merge of " + ", ".join(selected)
            + "; human review and improvement evidence are required."
        ),
        "owners": owners,
        "task_families": families,
        "tools": tools,
        "applies_when": applies,
        "does_not_apply_when": excludes,
        "variants": [],
        "provenance": {
            "source_skills": selected,
            "experiments": [],
            "evidence": [],
        },
        "improvements": [],
    }

    body_parts = ["# Merged capability draft"]
    for source in sources:
        body_parts.extend([
            "",
            f"## Source: {source.id}",
            source.body.strip(),
        ])
    body_parts.extend([
        "",
        "## Merge review required",
        "Remove duplication, preserve every source failure mode, and add "
        "machine-readable improvement evidence before publication.",
    ])

    cases = {}
    for source in sources:
        for case in source.eval_cases:
            cases.setdefault(case["id"], dict(case))
    cases_document = {
        "schema_version": 1,
        "cases": [cases[key] for key in sorted(cases)],
    }
    prefix = f"skills/merged/{merged_id}"
    return {
        f"{prefix}/manifest.json": json.dumps(
            manifest, ensure_ascii=False, indent=2
        ),
        f"{prefix}/SKILL.md": "\n".join(body_parts).rstrip() + "\n",
        f"{prefix}/evals/cases.json": json.dumps(
            cases_document, ensure_ascii=False, indent=2
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("validate", "find-duplicates", "merge-draft"),
    )
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--threshold", type=float, default=0.65)
    parser.add_argument("--skill-id", action="append", default=[])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    snapshot = load_registry(
        read_registry_files(args.root),
        commit="working-tree",
    )
    if args.action == "validate":
        result = {
            "skills": len(snapshot.skills),
            "active": sum(
                skill.status == "active" for skill in snapshot.skills
            ),
            "digest": snapshot.digest,
        }
    elif args.action == "find-duplicates":
        result = find_duplicate_groups(snapshot, args.threshold)
    else:
        if args.output is None:
            parser.error("merge-draft requires --output")
        files = render_merge_draft(snapshot, args.skill_id)
        if args.output.exists() and any(args.output.iterdir()):
            parser.error("output directory must be absent or empty")
        for relative, text in files.items():
            target = args.output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        result = sorted(files)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
