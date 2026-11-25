"""Normalize Lead proposals into executable task graphs, including revisions."""
import json
import re
from pathlib import PurePosixPath

MAX_TASK_STEPS = 60
MIN_TASK_DEADLINE_SEC = 30
MAX_TASK_DEADLINE_SEC = 3_600
MAX_TASK_ROOM_CHARS = 16_000
MAX_TASK_MEMORY_TOP_K = 8
REPAIR_MIN_STEPS = 30
MAX_GRAPH_TASKS = 32


def revision_capacity(max_tasks):
    """Keep the opening plan small while allowing bounded later changes."""
    return min(MAX_GRAPH_TASKS, max(12, max_tasks + 4))


class PlanError(ValueError):
    pass


class ClarificationRequired(PlanError):
    pass


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise PlanError("expected nonempty text")
    return value.strip()


def _strings(value):
    if not isinstance(value, list):
        raise PlanError("expected a list of strings")
    return [_text(item) for item in value]


def _task_budget(row):
    """Validate optional per-task runtime budgets; absent means scenario default."""
    result = {}
    if "max_steps" in row:
        value = row["max_steps"]
        if type(value) is not int or not 1 <= value <= MAX_TASK_STEPS:
            raise PlanError(
                f"max_steps must be an integer in 1..{MAX_TASK_STEPS}"
            )
        result["max_steps"] = value
    if "deadline_sec" in row:
        value = row["deadline_sec"]
        if (
            type(value) is not int
            or not MIN_TASK_DEADLINE_SEC <= value <= MAX_TASK_DEADLINE_SEC
        ):
            raise PlanError(
                "deadline_sec must be an integer in "
                f"{MIN_TASK_DEADLINE_SEC}..{MAX_TASK_DEADLINE_SEC}"
            )
        result["deadline_sec"] = value
    if "context" in row:
        value = row["context"]
        if not isinstance(value, dict):
            raise PlanError("context must be an object")
        unknown = set(value) - {"room_chars", "memory_top_k"}
        if unknown:
            raise PlanError(f"unknown context keys: {sorted(unknown)}")
        context = {}
        if "room_chars" in value:
            room = value["room_chars"]
            if type(room) is not int or not 0 <= room <= MAX_TASK_ROOM_CHARS:
                raise PlanError(
                    f"context.room_chars must be an integer in 0..{MAX_TASK_ROOM_CHARS}"
                )
            context["room_chars"] = room
        if "memory_top_k" in value:
            k = value["memory_top_k"]
            if type(k) is not int or not 1 <= k <= MAX_TASK_MEMORY_TOP_K:
                raise PlanError(
                    f"context.memory_top_k must be an integer in 1..{MAX_TASK_MEMORY_TOP_K}"
                )
            context["memory_top_k"] = k
        result["context"] = context
    return result


def _path(value):
    value = _text(value)
    if (any(ord(c) < 32 for c in value) or "\\" in value or ":" in value or PurePosixPath(value).is_absolute()
            or any(p in {"", ".", ".."} for p in value.split("/"))
            or any(re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", p)
                   or p.endswith((".", " ")) or any(c in p for c in '<>"|?*')
                   for p in value.split("/"))):
        raise PlanError("artifact paths must be portable relative file paths")
    return value


def _artifact_path(value):
    value = _path(value)
    if len(value) > 240 or any(not re.fullmatch(r"[\w.-]+", part) for part in value.split("/")):
        raise PlanError("artifact names allow letters, digits, underscore, hyphen and dot only; put instructions in description")
    if value.split("/")[0].casefold() == "goal_runs":
        raise PlanError("goal_runs is reserved")
    return value


def _bind_artifact_inputs(tasks, records, requested):
    """Resolve accepted inputs within this run before checking the revised DAG."""
    by_id = {}
    by_path = {}
    for producer, record in records.items():
        if record.get("status") != "success":
            continue
        for artifact in record.get("registered_artifacts", []):
            by_id[artifact["id"]] = producer
            by_path.setdefault(artifact["filename"], set()).add(producer)

    for ident, row in tasks.items():
        if records.get(ident, {}).get("status") == "success":
            if requested[ident]:
                raise PlanError(f"cannot bind new inputs on completed task {ident}")
            continue
        deps = row["depends_on"]
        brief = "\n".join([row["description"], *row["acceptance"]])
        # Older leads put the registered ID directly in the revised brief.
        refs = [*requested[ident], *re.findall(r"\bartifact-[0-9a-f]{32}\b", brief)]
        for ref in refs:
            if ref not in by_id:
                raise PlanError(f"{ident}: unknown or unaccepted input artifact {ref}")
            if by_id[ref] not in deps:
                deps.append(by_id[ref])

        # A repair may cite a registered path before the Lead knows its ID.
        # Only resolve an exact path inside the existing dependency chain.
        ancestors = set()
        pending = list(deps)
        while pending:
            upstream = pending.pop()
            if upstream not in ancestors and upstream in tasks:
                ancestors.add(upstream)
                pending.extend(tasks[upstream]["depends_on"])
        for path, producers in by_path.items():
            owners = ancestors & producers
            if not owners or owners.intersection(deps):
                continue
            if re.search(r"(?<![\w./-])" + re.escape(path) + r"(?![\w/-]|\.\w)", brief):
                if len(owners) != 1:
                    raise PlanError(f"{ident}: ambiguous input {path}; specify its artifact ID")
                deps.append(next(iter(owners)))


def _resolve_task_keys(rows):
    # Resolve every key once, including aliases on full revisions with existing IDs.
    if not all(isinstance(row, dict) for row in rows):
        raise PlanError("task must be an object")
    used = {_text(row["id"]) for row in rows if "id" in row}
    reserved = {_text(row["key"]) for row in rows if "key" in row}
    aliases = {ident: ident for ident in used}
    declared = set()
    numbered = []
    for row in rows:
        ident = row.get("id")
        if ident is None:
            number = 1
            while f"task_{number:03d}" in used or f"task_{number:03d}" in reserved:
                number += 1
            ident = f"task_{number:03d}"
            used.add(ident)
        key = _text(row.get("key", row.get("id")))
        if key in declared or (key in used and key != ident) or aliases.get(key, ident) != ident:
            raise PlanError(f"duplicate or ambiguous task key: {key}")
        aliases[key] = ident
        declared.add(key)
        numbered.append({**row, "id": ident, **({"managed": True} if "id" not in row else {})})
    return numbered, aliases


def validate_plan(data, members, max_tasks=12, *, records=None):
    """Return a normalized, topologically sorted plan; never guess missing fields."""
    questions = _strings(data.get("questions", []))
    if questions:
        raise ClarificationRequired("; ".join(questions))
    rows = data.get("tasks")
    if not isinstance(rows, list) or not 1 <= len(rows) <= max_tasks:
        raise PlanError(f"plan must have 1..{max_tasks} tasks")
    rows, aliases = _resolve_task_keys(rows)
    tasks = {}
    for row in rows:
        if not isinstance(row, dict):
            raise PlanError("task must be an object")
        ident = _text(row.get("id"))
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", ident) or ident in tasks:
            raise PlanError("task IDs must be unique lowercase identifiers")
        owner = _text(row.get("assignee"))
        if owner not in members:
            raise PlanError(f"unknown assignee: {owner}")
        managed = row.get("managed", "outputs" not in row)
        outputs = [] if managed else [_artifact_path(p) for p in _strings(row.get("outputs"))]
        lowered = [p.casefold() for p in outputs]
        if any(p.split("/")[0] == "goal_runs" for p in lowered):
            raise PlanError("goal_runs is reserved for task evidence")
        if (not outputs and not managed) or len(set(lowered)) != len(outputs):
            raise PlanError("each task needs distinct outputs")
        if any(a != b and b.startswith(a + "/") for a in lowered for b in lowered):
            raise PlanError("output file/directory collision")
        criteria = _strings(row.get("acceptance"))
        if not criteria:
            raise PlanError("each task needs acceptance criteria")
        tasks[ident] = dict(id=ident, assignee=owner,
            description=_text(row.get("description")), outputs=outputs,
            acceptance=criteria, depends_on=[aliases.get(key, key) for key in _strings(row.get("depends_on", []))],
            assignment_reason=_text(row.get("assignment_reason")))
        reviews = [aliases.get(key, key) for key in _strings(row.get("review_of", []))]
        if reviews:
            tasks[ident]["review_of"] = list(dict.fromkeys(reviews))
        if "corrects" in row:
            key = _text(row["corrects"])
            tasks[ident]["corrects"] = aliases.get(key, key)
        edges = tasks[ident]["depends_on"] + reviews
        if "corrects" in row:
            edges.append(tasks[ident]["corrects"])
        tasks[ident]["depends_on"] = list(dict.fromkeys(edges))
        tasks[ident].update(_task_budget(row))
        if managed:
            tasks[ident].update(managed=True, deliverables=_strings(row.get("deliverables", [row["description"]])))
    requested = {row["id"]: _strings(row.get("input_artifact_ids", [])) for row in rows}
    if records or any(requested.values()):
        _bind_artifact_inputs(tasks, records or {}, requested)
    for row in tasks.values():
        if any(dep not in tasks or dep == row["id"] for dep in row["depends_on"]):
            raise PlanError("unknown or self dependency")
    ordered = []
    remaining = dict(tasks)
    while remaining:
        ready = [k for k, row in remaining.items()
                 if all(d not in remaining for d in row["depends_on"])]
        if not ready:
            raise PlanError("dependency cycle")
        ordered.extend(remaining.pop(k) for k in ready)
    _bind_review_inputs(ordered, tasks, records or {})
    return {"tasks": ordered}


def _bind_review_inputs(ordered, tasks, records):
    # Auditors receive the evidence their subjects used. An ordinary dependency
    # still exposes only the producer's own accepted files.
    for row in ordered:
        subjects = list(row.get("review_of", []))
        if "corrects" in row:
            report = tasks[row["corrects"]]
            if report.get("review_of"):
                subjects.extend(report["review_of"])
            elif records.get(report["id"], {}).get("review", {}).get("blocking_findings"):
                subjects.extend(report["depends_on"])
            else:
                raise PlanError("corrects must reference a review task or a report with blocking findings")
        if subjects and not (row.get("managed") and all(tasks[key].get("managed") for key in subjects)):
            raise PlanError("review and correction edges require registered deliverables")
        parents = list(subjects)
        for key in parents:
            for parent in tasks[key]["depends_on"]:
                if parent not in parents:
                    parents.append(parent)
        row["depends_on"] = list(dict.fromkeys([*row["depends_on"], *parents]))


def _plan_signature(plan):
    """Ignore cosmetic explanations and ordering when detecting plan churn."""
    rows = []
    for row in plan["tasks"]:
        normalized = {k: v for k, v in row.items() if k != "assignment_reason"}
        for key in ("outputs", "acceptance", "depends_on"):
            normalized[key] = sorted(normalized[key])
        rows.append(normalized)
    return json.dumps(sorted(rows, key=lambda r: r["id"]), sort_keys=True)


def validate_revision(current, proposed, records, members, max_tasks, seen):
    plan = validate_plan(proposed, members, max_tasks, records=records)
    before = {row["id"]: row for row in current["tasks"]}
    after = {row["id"]: row for row in plan["tasks"]}
    for ident, record in records.items():
        if record["status"] == "success" and after.get(ident) != before[ident]:
            raise PlanError(f"completed task {ident} is immutable")
    for ident in before.keys() & after.keys():
        if not set(before[ident]["acceptance"]) <= set(after[ident]["acceptance"]):
            raise PlanError(f"cannot weaken acceptance criteria for {ident}")
        if records.get(ident, {}).get("status") == "failure" and _plan_signature(
                {"tasks": [before[ident]]}) == _plan_signature({"tasks": [after[ident]]}):
            raise PlanError(f"failed task {ident} requires a substantive correction")
    if _plan_signature(plan) in seen:
        raise PlanError("unchanged or previously used plan")
    return plan


def merge_revision(current, decision, *, completed_ids=(), repair_ids=()):
    """Apply partial edits and retain existing requirements in their original order."""
    decision = dict(decision)
    before = {r["id"]: r for r in current["tasks"]}
    completed_ids = set(completed_ids)
    if "updates" in decision:
        if "tasks" in decision or not isinstance(decision["updates"], list):
            raise PlanError("supply updates or tasks, not both")
        merged = {k: dict(v) for k,v in before.items()}
        seen = set()
        for patch in decision["updates"]:
            ident = _text(patch.get("id", patch.get("key")))
            if ident in seen:
                raise PlanError("duplicate task update")
            seen.add(ident)
            merged[ident] = {**merged.get(ident, {}), **patch}
        decision["tasks"] = list(merged.values())
    # Keyed full revisions often describe the same work without repeating old
    # IDs. Match high-overlap rows before the allocator assigns new IDs, or a
    # new draft can accidentally inherit the ID of an unrelated old fact-check.
    rows = [dict(row) for row in decision.get("tasks", [])]
    represented = {
        row.get("id") for row in rows if row.get("id") in before
    }
    available = [
        ident
        for ident in before
        if ident not in completed_ids and ident not in represented
    ]
    pairs = []
    for row in rows:
        if row.get("id"):
            continue
        new_terms = set(re.findall(
            r"[\w-]+",
            " ".join([
                str(row.get("key", "")),
                str(row.get("description", "")),
                *_strings(row.get("acceptance", [])),
                *_strings(row.get("deliverables", [])),
            ]).casefold(),
        ))
        for ident in available:
            old = before[ident]
            old_terms = set(re.findall(
                r"[\w-]+",
                " ".join([
                    old["description"],
                    *old["acceptance"],
                    *old.get("deliverables", []),
                ]).casefold(),
            ))
            overlap = len(old_terms & new_terms)
            if overlap >= 2:
                pairs.append((overlap, ident, row))
    used_rows = set()
    used_ids = set()
    for _, ident, row in sorted(
        pairs, key=lambda item: (-item[0], item[1]), reverse=False
    ):
        marker = id(row)
        if marker in used_rows or ident in used_ids:
            continue
        row["id"] = ident
        used_rows.add(marker)
        used_ids.add(ident)
    decision["tasks"] = rows

    rows = []
    supplied = set()
    repair_ids = set(repair_ids)
    for row in decision["tasks"]:
        row = dict(row)
        row_id = row.get("id") or row.get("key")
        is_repair = row_id in repair_ids or row.get("id") not in before
        if is_repair:
            row["max_steps"] = max(
                REPAIR_MIN_STEPS, int(row.get("max_steps", 0))
            )
        supplied.add(row.get("id") or row.get("key"))
        if row.get("id") in before:
            old = before[row["id"]]
            if old.get("managed"):
                row["managed"] = True
                row.setdefault("deliverables", old["deliverables"])
            row["acceptance"] = old["acceptance"] + [c for c in _strings(row.get("acceptance", [])) if c not in old["acceptance"]]
            row["outputs"] = old["outputs"] + [p for p in _strings(row.get("outputs", [])) if p not in old["outputs"]]
        elif not row.get("assignment_reason"):
            # Repairs may add a corrective task without repeating the reason
            # already supplied at the decision level.
            row["assignment_reason"] = _text(decision.get("reason"))
        rows.append(row)
    # A Lead may return only the corrective additions. Successful tasks are
    # immutable framework state and must remain available as dependencies.
    for row in current["tasks"]:
        if row["id"] in completed_ids and row["id"] not in supplied:
            rows.append(row)

    # A failed task may be replaced by a research/write split. The task identity
    # can change, but its acceptance obligations cannot disappear. Carry them to
    # the new task with the strongest lexical overlap so the final review still
    # checks the original contract.
    for ident in sorted(set(repair_ids) - supplied):
        old = before.get(ident)
        if old is None:
            continue
        candidates = [row for row in rows if row.get("id") not in before]
        if not candidates:
            raise PlanError(
                f"failed task {ident} was removed without a replacement task"
            )
        old_words = set(re.findall(
            r"[\w-]+",
            " ".join([old["description"], *old["acceptance"]]).casefold(),
        ))

        def overlap(row):
            new_words = set(re.findall(
                r"[\w-]+",
                " ".join([row.get("description", ""), *_strings(row.get("acceptance", []))]).casefold(),
            ))
            return len(old_words & new_words)

        replacement = max(candidates, key=overlap)
        replacement["acceptance"] = _strings(replacement.get("acceptance", []))
        replacement["acceptance"] += [
            criterion
            for criterion in old["acceptance"]
            if criterion not in replacement["acceptance"]
        ]
        if old.get("managed"):
            replacement["deliverables"] = list(dict.fromkeys([
                *_strings(replacement.get("deliverables", [])),
                *old.get("deliverables", []),
            ]))
    decision["tasks"] = rows
    return decision
