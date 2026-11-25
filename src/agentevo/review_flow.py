"""Task acceptance and change requests against reviewed artifact versions."""


from .protocol import FINDINGS, validate


MAX_AUTOMATIC_REVISIONS = 2


def checked_findings(findings, subjects):
    validate(findings, FINDINGS)
    for finding in findings:
        if not finding["correction"].strip():
            raise ValueError("Provide a nonempty correction for the reviewed artifact")
        ident = finding["artifact_id"]
        if ident not in subjects:
            raise ValueError(f"Unknown reviewed artifact {ident!r}. Allowed IDs: {sorted(subjects)}")
    return findings


def review_verdict(reply, *, subjects=None, submissions=()):
    """Only an accepted audit can open a change request against an upstream author."""
    detail = reply["detail"].strip()
    if detail.casefold().strip(" .!。") in {"", "placeholder", "n/a", "tbd", "yes", "no", "ok", "pass", "fail", "passed", "failed"}:
        raise ValueError("Cite a concrete observation supporting the verdict; for failure, "
                         "identify the unmet requirement and what evidence or correction is needed")
    findings = reply.get("blocking_findings", [])
    own_ids = {entry["id"] for entry in submissions}
    own_defect = any(item["artifact_id"] in own_ids for item in findings)
    passed = reply["passed"] and not own_defect
    verdict = dict(passed=passed, status="passed" if passed else "failed",
                   detail=detail, needs_replan=reply.get("needs_replan", False))
    if subjects is None:
        return verdict
    if not passed:
        # Return actionable comments to the task owner. Unverified references
        # in a rejected report never gain authority over another task.
        verdict["task_feedback"] = list(dict.fromkeys(item["correction"].strip() for item in findings))
        return verdict
    verdict["blocking_findings"] = checked_findings(findings, subjects)
    return verdict


def current_files(catalog, versions):
    """Keep the newest snapshot per logical task and path, including recheck reports."""
    def version(entry):
        return versions.get(entry["task_id"], {}).get("version", 1)

    replaced = {entry["replaces"] for entry in catalog.values() if "replaces" in entry}
    selected = {}
    live = ((ident, entry) for ident, entry in catalog.items() if ident not in replaced)
    for ident, entry in sorted(live, key=lambda pair: version(pair[1])):
        producer = entry["task_id"]
        owner = versions.get(producer, {}).get("task_id", producer)
        selected[owner, entry["filename"].casefold()] = ident
    return {ident: catalog[ident] for ident in selected.values()}


def review_subjects(row, catalog, versions):
    def owner(task_id):
        return versions.get(task_id, {}).get("task_id", task_id)
    owners = {owner(task_id) for task_id in row.get("review_of", ())}
    return {key: item["filename"] for key, item in catalog.items() if owner(item["task_id"]) in owners}


def merge_findings(*groups):
    return [{"artifact_id": key, "correction": detail} for key, detail in dict.fromkeys(
        (item["artifact_id"], item["correction"].strip()) for group in groups for item in group)]


class ReviewState:
    """Derive delivery gates from the existing task ledger, without a second state store."""

    def __init__(self, plan, records):
        rows = {row["id"]: row for row in plan["tasks"]}
        successful = {key: rec for key, rec in records.items() if rec.get("status") == "success"}
        findings = {key: rec["review"]["blocking_findings"] for key, rec in successful.items()
                    if rec.get("review", {}).get("blocking_findings")}
        objections = {}
        for report, issues in findings.items():
            for issue in issues:
                objections.setdefault(issue["artifact_id"], set()).add(report)
        self.rejected = set(objections)

        inspected = set()
        replacements = {}
        for key, rec in successful.items():
            row = rows[key]
            for subject in row.get("review_of", []):
                inspected.update(a["id"] for a in successful[subject].get("registered_artifacts", []))
            if row.get("corrects"):
                for artifact in rec.get("registered_artifacts", []):
                    if artifact.get("replaces"):
                        issue = (row["corrects"], artifact["replaces"])
                        replacements.setdefault(issue, set()).add(artifact["id"])

        # A replacement must be inspected, and its own objections cleared.
        # Keep separate reports on the same file independent.
        verified = inspected - self.rejected
        while True:
            resolved = {issue for issue, versions in replacements.items() if verified & versions}
            cleared = {ident for ident in inspected & self.rejected
                       if all((report, ident) in resolved for report in objections[ident])}
            if cleared <= verified:
                break
            verified.update(cleared)
        replacement_versions = set().union(*replacements.values())
        self.unverified_replacements = replacement_versions - verified
        self.open = {}
        for report, issues in findings.items():
            pending = [item for item in issues if (report, item["artifact_id"]) not in resolved]
            if pending:
                self.open[report] = pending

    def missing_followup(self, plan, records):
        """An unfinished correction must feed a recheck before this plan can close a finding."""
        rows = plan["tasks"]
        awaiting_recheck = {subject for row in rows
                            if records.get(row["id"], {}).get("status") != "success"
                            for subject in row.get("review_of", [])}
        missing = []
        for report, issues in self.open.items():
            needed = {f["artifact_id"] for f in issues}
            for fix in rows:
                if fix.get("corrects") != report:
                    continue
                result = records.get(fix["id"], {})
                if fix["id"] in awaiting_recheck and result.get("status") != "success":
                    needed.clear()  # Registration will require every reported correction.
                    break
                for artifact in result.get("registered_artifacts", []):
                    # A further rejection on the replacement has its own follow-up.
                    if fix["id"] in awaiting_recheck or artifact["id"] in self.rejected:
                        needed.discard(artifact.get("replaces"))
            if needed:
                missing.append(report)
        return missing

    def delivery_catalog(self, catalog):
        # Forwarding a snapshot under another ID preserves the review restriction.
        blocked = self.rejected | self.unverified_replacements
        while True:
            aliases = {key for key, item in catalog.items() if item.get("source_artifact") in blocked}
            if aliases <= blocked:
                return {key: item for key, item in catalog.items() if key not in blocked}
            blocked.update(aliases)


def _revision_task(template, ident, description, reason, **edges):
    fields = {key: template[key] for key in (
        "assignee", "acceptance", "deliverables", "max_steps", "deadline_sec", "context"
    ) if key in template}
    return dict(fields, id=ident, managed=True, assignment_reason=reason,
                description=description, **edges)


def automatic_revision(plan, records, signals):
    """Route an isolated version objection to its author and independent reviewer.

    Keep accepted snapshots immutable. Execution nodes link the new artifact
    version to its original work and report. A change in scope or ownership
    still belongs to the Lead.
    """
    state = ReviewState(plan, records)
    reports = state.missing_followup(plan, records)
    if len(reports) != 1 or any(s["task_id"] != reports[0] or s["review"].get("needs_replan")
                                for s in signals):
        return None
    rows = {row["id"]: row for row in plan["tasks"]}
    report_id, = reports
    report = rows[report_id]
    subjects = report.get("review_of", [])
    affected = {issue["artifact_id"] for issue in state.open[report_id]}
    if len(subjects) != 1:
        return None
    author = rows[subjects[0]]
    versions = plan.get("task_versions", {})
    latest_author = versions.get(author["id"], {}).get("task_id", author["id"])
    owned = {item["id"] for key, record in records.items()
             if versions.get(key, {}).get("task_id", key) == latest_author
             for item in record.get("registered_artifacts", [])}
    if not affected <= owned or author["assignee"] == report["assignee"]:
        return None
    # A consumer already planned against the old version needs a routing decision.
    if any(r["id"] != report_id and {author["id"], report_id}.intersection(r["depends_on"])
           for r in rows.values()):
        return None
    def next_version(row):
        previous = versions.get(row["id"], {"task_id": row["id"], "version": 1})
        return {**previous, "version": previous["version"] + 1}

    author_version = next_version(author)
    if author_version["version"] > 1 + MAX_AUTOMATIC_REVISIONS:
        return None
    origin = rows[author_version["task_id"]]
    # Allocate unused execution IDs even when the opening plan used custom keys.
    free = (f"task_{n:03d}" for n in range(1, len(rows) + 3) if f"task_{n:03d}" not in rows)
    fix_id, check_id = next(free), next(free)
    reason = f"Version {author_version['version']} of {origin['id']} for findings in {report_id}"
    updates = [
        _revision_task(origin, fix_id, f"Revise the registered deliverables. {origin['description']}",
                reason, corrects=report_id),
        _revision_task(report, check_id, "Independently recheck the revised deliverables against the "
                "original requirements and the reported findings.", reason, review_of=[fix_id]),
    ]
    return {
        "reason": reason,
        "updates": updates,
        "task_versions": {fix_id: author_version, check_id: next_version(report)},
    }
