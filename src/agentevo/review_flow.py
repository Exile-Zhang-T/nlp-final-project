"""Review findings are attached to accepted artifact versions within a single goal."""


from .protocol import FINDINGS, validate


def checked_findings(findings, subjects):
    validate(findings, FINDINGS)
    for finding in findings:
        if finding["artifact_id"] not in subjects or not finding["correction"].strip():
            raise ValueError("a blocking finding needs a reviewed artifact ID and a concrete correction")
    return findings


def review_subjects(row, upstream):
    owners = set(row.get("review_of", ()))
    return {key: item["filename"] for key, item in upstream.items() if item["task_id"] in owners}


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
