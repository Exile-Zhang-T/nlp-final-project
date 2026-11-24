"""Identity-bound skills. Only structured methods and reviewed registry references cross rooms."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
import sqlite3


# Text comes from the framework, never from a previous room. A private method
# combines a task purpose and the ordered operations that actually succeeded.
_PURPOSES = {
    "verification": r"\b(?:verify|verification|review|audit|fact.check|test(?:ing|s)?)\b|验收|核查|审查|测试",
    "research": r"\b(?:research|sources?|evidence|retrieval|investigate)\b|研究|调研|取证|来源",
    "writing": r"\b(?:writ(?:e|ing)|draft|report|article|edit|summari[sz]e)\b|写作|撰写|报告|文章",
    "implementation": r"\b(?:implement(?:ation)?|develop|build|code|python|software)\b|实现|开发|编程|代码",
}
_STEPS = {
    "web_search": "Locate evidence from relevant sources",
    "read_human_message": "Consult the user-supplied material",
    "read_file": "Inspect the relevant files in the current workspace",
    "search_files": "Locate the relevant material within the inputs",
    "ask_user": "Resolve an outstanding decision with the user",
    "write_file": "Prepare the deliverable in the current workspace",
    "run_command": "Execute the work and inspect the result",
    "run_python": "Run Python and inspect its result",
    "submit_artifact": "Register the selected deliverable",
}


def purposes(text):
    hits = []
    for name, pattern in _PURPOSES.items():
        match = re.search(pattern, text, re.I)
        if match:
            hits.append((match.start(), name))
    return [name for _, name in sorted(hits)]


def observed_method(brief, tools, covered=None):
    topics = purposes(brief)
    steps = tuple(dict.fromkeys(tool for tool in tools if tool in _STEPS and (covered is None or tool not in covered)))
    if not topics:
        return None
    if covered is not None:
        # A contribution alongside reviewed guidance must add a substantive
        # operation. Routine writing/registration alone duplicates its method.
        substantive = {"ask_user", "web_search", "run_python", "run_command", "search_files"}
        if not substantive.intersection(steps):
            return None
    elif len(steps) < 2 or not {"write_file", "submit_artifact", "run_python", "run_command"}.intersection(steps):
        return None
    # The leading purpose distinguishes, for example, an independent review
    # from drafting a report using the same tools.
    topic = topics[0]
    digest = hashlib.sha256(json.dumps([topic, steps]).encode()).hexdigest()[:16]
    return f"practice-{topic}-{digest}", topic, steps


@dataclass(frozen=True)
class Expertise:
    skill_id: str
    version: str
    title: str
    purpose: str
    steps: tuple
    positives: int
    attempts: int
    accepted: int

    @property
    def weight(self):
        return (self.positives + 1) / (self.attempts + 2)

    @property
    def active(self):
        return self.attempts < 5 or self.weight >= 0.4

    def summary(self):
        return dict(skill_id=self.skill_id, version=self.version, name=self.title,
                    steps=[_STEPS[s] for s in self.steps], accepted=self.accepted,
                    positive=self.positives, observations=self.attempts)

    def guidance(self):
        return "; then ".join(_STEPS[step] for step in self.steps) + "."


@dataclass(frozen=True)
class Portfolio:
    """Frozen personal view for one run. Contains no group identifiers or source material."""
    items: tuple = ()

    def summary(self, query, snapshot, limit=4):
        if not self.items:
            return []
        topics = purposes(query)
        public = {m.skill_id for m in snapshot.retrieve(query, k=limit)} if snapshot and query.strip() else set()
        return [x.summary() for x in self.items if x.active and x.accepted and x.positives and
                (x.skill_id in public or (x.steps and x.purpose in topics))][:limit]

    def select(self, query, tools, public, limit, snapshot):
        if not limit:
            return [], []
        known = {(x.skill_id, x.version): x for x in self.items}
        versions = {s.id: s.version for s in snapshot.skills} if snapshot else {}
        def experience(match):
            return known.get((match.skill_id, versions.get(match.skill_id)))
        shared = [m for m in public if experience(m) is None or experience(m).active]
        shared.sort(key=lambda m: -(m.score * (experience(m).weight if experience(m) else 0.5)))
        topics = purposes(query)
        private = [x for x in self.items if x.steps and x.active and x.accepted and x.positives and
                   x.purpose in topics and set(x.steps).issubset(tools)]
        # Keep room for a relevant reviewed procedure. One allowance covers both scopes.
        if shared and private and limit > 1:
            shared = shared[:limit - 1]
        return shared[:limit], private[:max(0, limit - len(shared))]


def aliases(snapshot):
    """A reviewed manifest can absorb several private methods or historical playbooks."""
    result = {}
    if snapshot:
        for skill in snapshot.skills:
            if skill.status == "active":
                p = skill.manifest["provenance"]
                for key in (skill.id, *p["source_skills"], *p["evidence"]):
                    if key.startswith(("practice-", "legacy-sha256:")):
                        result[key] = skill
    return result


_SCHEMA = """
CREATE TABLE IF NOT EXISTS skill_methods(
    id TEXT PRIMARY KEY, purpose TEXT NOT NULL, steps TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS skill_observations(
    id INTEGER PRIMARY KEY, group_id TEXT NOT NULL, agent_id TEXT NOT NULL,
    run_id TEXT NOT NULL, task_id TEXT NOT NULL, revision INTEGER NOT NULL,
    skill_id TEXT NOT NULL, version TEXT NOT NULL, variant TEXT NOT NULL DEFAULT '',
    accepted INTEGER NOT NULL, rating INTEGER, observed INTEGER NOT NULL,
    scope TEXT NOT NULL, legacy_digest TEXT NOT NULL DEFAULT '',
    historical_votes INTEGER NOT NULL DEFAULT 0, historical_positive INTEGER NOT NULL DEFAULT 0,
    UNIQUE(group_id, agent_id, run_id, task_id, revision, skill_id, version, variant, scope));
CREATE INDEX IF NOT EXISTS skill_observations_owner ON skill_observations(agent_id);
CREATE INDEX IF NOT EXISTS skill_observations_group ON skill_observations(group_id);
"""


class SkillExperience:
    def __init__(self, connect):
        self.connect = connect
        with connect() as db:
            db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            upgrading = "scope" not in {r[1] for r in db.execute("PRAGMA table_info(skill_observations)")}
            if upgrading:
                # A workbench can already be running the first identity-ledger schema.
                db.execute("ALTER TABLE skill_observations ADD COLUMN scope TEXT NOT NULL DEFAULT 'public'")
                db.execute("ALTER TABLE skill_observations ADD COLUMN historical_votes INTEGER NOT NULL DEFAULT 0")
                db.execute("ALTER TABLE skill_observations ADD COLUMN historical_positive INTEGER NOT NULL DEFAULT 0")
                db.execute("""UPDATE skill_observations SET scope='private' WHERE version='1'
                              AND skill_id IN (SELECT id FROM skill_methods)""")
            if "group_assets" in tables:
                db.execute("ALTER TABLE group_assets RENAME TO archived_group_assets")
                self._import_assets(db)
            elif upgrading and "archived_group_assets" in tables:
                self._import_assets(db)

    @staticmethod
    def _save_method(db, method):
        ident, topic, steps = method
        db.execute("INSERT OR IGNORE INTO skill_methods VALUES (?,?,?)", (ident, topic, json.dumps(steps)))

    @staticmethod
    def _insert(db, source, skill, version, variant, accepted, observed, *, scope="public", digest="", votes=0, positive=0):
        db.execute("""INSERT INTO skill_observations
            (group_id,agent_id,run_id,task_id,revision,skill_id,version,variant,accepted,observed,scope,legacy_digest,historical_votes,historical_positive)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                   (*source, skill, version, variant or "", int(accepted), int(observed), scope, digest, votes, positive))

    def _import_assets(self, db):
        # Parse only the known old template. The archive preserves original
        # text and ratings, including lessons with no trustworthy author.
        rows = db.execute("""SELECT a.group_id,a.payload,g.data FROM archived_group_assets a
                             JOIN groups g ON g.id=a.group_id WHERE a.kind='skill'""")
        for gid, raw, group in rows:
            item = json.loads(raw)
            body = item.get("body", "")
            match = re.search(r"(?m)^2\. Observed successful tool sequence: ([^\n]+)", body)
            author = item.get("source_agents") or item.get("agent_roles") or []
            members = json.loads(group)["members"]
            owners = [p["id"] for p in members if [p["name"]] == author]
            if len(owners) != 1 or not match:
                continue
            tools = re.findall(r"(?:^| → )([a-z_]+)\(", match[1])
            method = observed_method(body.partition("\n1. ")[0], tools)
            if method:
                self._save_method(db, method)
                digest = hashlib.sha256(body.partition("\nEvidence: episode ")[0].encode()).hexdigest()
                source = (gid, owners[0], "legacy", item["skill_id"], 0)
                votes = max(0, int(item.get("use_count", 0)))
                positive = min(votes, max(0, int(item.get("success_count", 0))))
                # The old file includes the first sentence of the brief. A
                # later classifier may label it differently; keep its original
                # observation when upgrading an existing ledger.
                updated = db.execute("""UPDATE skill_observations SET historical_votes=?, historical_positive=?
                    WHERE group_id=? AND agent_id=? AND run_id=? AND task_id=? AND revision=?""",
                    (votes, positive, *source))
                if not updated.rowcount:
                    self._insert(db, source, method[0], "1", "", True, True, scope="private",
                                 digest="legacy-sha256:" + digest, votes=votes, positive=positive)

    def record(self, gid, aid, event, snapshot):
        source = (gid, aid, event["run_id"], event["task_id"], event["plan_version"])
        passed = event["status"] == "success" and (event.get("review") or {}).get("passed") is True
        available = {s.id: s for s in snapshot.skills} if snapshot else {}
        matches = [m for m in event.get("registry_skills", []) if m["skill_id"] in available]
        covered = set()
        for match in matches:
            shared = available[match["skill_id"]]
            covered.update(shared.tools)
            for variant in shared.variants:
                if variant.id == match.get("variant"):
                    covered.update(variant.tools)
        method = observed_method(event["description"], event.get("successful_tools", []), covered if matches else None) if passed else None
        with self.connect() as db:
            for m in matches:
                s = available[m["skill_id"]]
                self._insert(db, source, s.id, s.version, m.get("variant"), passed, False)
            for ident in event.get("private_skills", []):
                self._insert(db, source, ident, "1", "", passed, bool(method and method[0] == ident), scope="private")
            if method and method[0] not in event.get("private_skills", []):
                public = aliases(snapshot).get(method[0])
                if public:
                    if not any(m["skill_id"] == public.id for m in matches):
                        self._insert(db, source, public.id, public.version, "", passed, True)
                else:
                    self._save_method(db, method)
                    self._insert(db, source, method[0], "1", "", passed, True, scope="private")

    def portfolios(self, snapshot, owner=None):
        # Read once per run, before workers start. Concurrent completions in
        # another room become available on a later start.
        mapped = aliases(snapshot)
        catalog = {s.id: s for s in snapshot.skills} if snapshot else {}
        with self.connect() as db:
            rows = db.execute("""SELECT o.agent_id,o.skill_id,o.version,m.purpose,m.steps,o.legacy_digest,
                SUM(COALESCE(o.rating,o.accepted)+o.historical_positive),COUNT(*)+SUM(o.historical_votes),SUM(o.accepted) FROM skill_observations o
                LEFT JOIN skill_methods m ON o.scope='private' AND o.skill_id=m.id
                WHERE (? IS NULL OR o.agent_id=?)
                GROUP BY o.agent_id,o.skill_id,o.version,m.purpose,m.steps,o.legacy_digest""", (owner, owner)).fetchall()
        totals = {}
        for aid, ident, version, topic, steps, legacy, positives, attempts, accepted in rows:
            target = (mapped.get(legacy) or mapped.get(ident)) if steps else None
            if target:
                ident, version, steps = target.id, target.version, None
            shared = catalog.get(ident)
            if not steps and (not shared or shared.status != "active" or shared.version != version):
                continue
            key = (aid, ident, version)
            old = totals.get(key)
            totals[key] = Expertise(ident, version, shared.name if shared else topic, topic or "",
                                    tuple(json.loads(steps)) if steps else (),
                                    positives + (old.positives if old else 0), attempts + (old.attempts if old else 0),
                                    accepted + (old.accepted if old else 0))
        owners = {}
        for (aid, _, _), entry in totals.items():
            owners.setdefault(aid, []).append(entry)
        return {aid: Portfolio(tuple(sorted(entries, key=lambda x: (-x.weight, -x.accepted, x.skill_id))))
                for aid, entries in owners.items()}

    def group_records(self, gid, snapshot):
        mapped = aliases(snapshot)
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""SELECT o.*, m.steps, m.purpose FROM skill_observations o
                LEFT JOIN skill_methods m ON o.scope='private' AND m.id=o.skill_id WHERE o.group_id=? ORDER BY o.id""", (gid,)).fetchall()
            candidates = {r[0] for r in db.execute("""SELECT skill_id FROM skill_observations
                WHERE scope='private' AND observed=1 AND accepted=1 AND COALESCE(rating,1)=1 AND skill_id IN
                (SELECT skill_id FROM skill_observations WHERE group_id=?) GROUP BY skill_id
                HAVING COUNT(DISTINCT group_id)>=2""", (gid,))}
        result = []
        for row in rows:
            target = (mapped.get(row["legacy_digest"]) or mapped.get(row["skill_id"])) if row["steps"] else None
            private = bool(row["steps"]) and not target
            steps = json.loads(row["steps"]) if private else []
            result.append(dict(id=row["id"], agent_id=row["agent_id"], task_id=row["task_id"],
                               skill_id=target.id if target else row["skill_id"],
                               version=target.version if target else row["version"], variant=row["variant"],
                               scope="private" if private else "public", purpose=row["purpose"] if private else "",
                               procedure=[_STEPS[s] for s in steps], tools=steps,
                               accepted=bool(row["accepted"]), rating=row["rating"], observed=bool(row["observed"]),
                               proposed=private and row["skill_id"] in candidates and row["accepted"] and row["rating"] != 0))
        return result

    def feedback(self, gid, observation_id, success):
        if type(observation_id) is not int or type(success) is not bool:
            raise ValueError("expected an observation id and boolean feedback")
        with self.connect() as db:
            changed = db.execute("UPDATE skill_observations SET rating=? WHERE group_id=? AND id=?",
                                 (int(success), gid, observation_id))
            if changed.rowcount != 1:
                raise KeyError(observation_id)
        return {"id": observation_id, "rating": success}


def proposal_draft(row):
    """Registry-shaped draft for review. No chats, file paths or group IDs are exported."""
    if not row["proposed"]:
        raise ValueError("the method needs verified observations in two separate groups")
    ident, topic = row["skill_id"], row["purpose"]
    name = f"{topic.title()} procedure"
    manifest = dict(schema_version=1, id=ident, name=name, version="0.1.0", status="draft",
                    summary=name, owners=[row["agent_id"]], task_families=["goal_task"], tools=row["tools"],
                    applies_when=[f"The assignment requires {topic} with these tools."],
                    does_not_apply_when=[], variants=[], provenance=dict(source_skills=[], experiments=[],
                    evidence=["Verified procedures observed in at least two independent groups."]), improvements=[])
    return {"manifest.json": manifest, "SKILL.md": "# " + name + "\n\n" +
            "\n".join(f"{i}. {step}." for i, step in enumerate(row["procedure"], 1)) + "\n"}
