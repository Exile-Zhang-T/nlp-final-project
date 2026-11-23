# Shared Capability Skill Registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Git-backed canonical capability-skill registry that the agent runtime and web workbench pin per task, while keeping project playbooks local.

**Architecture:** A pure-Python registry loader validates capability directories and turns an immutable set of text files into a checksummed snapshot. A Git synchronization layer resolves a remote commit without modifying the working tree, caches the last-known-good snapshot, and supplies one snapshot to a group for its entire run. Agents receive only relevant canonical skills in addition to their private/project memory.

**Tech Stack:** Python 3.12, dataclasses, JSON, jsonschema, existing TF-IDF helpers, Git subprocesses, sqlite-backed `GroupService`, existing standard-library web workbench.

**Spec:** `docs/superpowers/specs/2026-11-23-shared-capability-skill-registry-design.md`

## Global Constraints

- Canonical capabilities live only under `skills/`.
- One capability has one directory and one globally unique ID.
- Model/tool differences live in controlled `variants/`, never duplicated capability directories.
- Active canonical skills require `SKILL.md`, `manifest.json`, and `evals/cases.json`.
- A group run pins one registry commit and never hot-reloads during execution.
- Synchronization reads Git objects without changing the worktree.
- Git or validation failure preserves and uses the last-known-good snapshot.
- No valid snapshot means no canonical skills, with an explicit diagnostic.
- Project playbooks remain local and are not exported automatically.
- Canonical changes are never written by runtime feedback.
- Agents may produce merge candidates; only human-reviewed PRs publish them.
- Evaluation commands run only in the sandbox.
- Existing local memory retrieval, sharing and feedback behavior must remain intact.

---

### Task 1: Registry model and strict validation

**Files:**
- Create: `src/agentevo/skill_registry.py`
- Create: `tests/test_skill_registry.py`

**Interfaces:**
- Consumes: text files arranged as `skills/<domain>/<capability>/...`.
- Produces:
  - `RegistryError(ValueError)`
  - `SkillVariant(id: str, path: str, models: tuple[str, ...], tools: tuple[str, ...], body: str)`
  - `CapabilitySkill(id, name, version, status, summary, owners, task_families, tools, applies_when, does_not_apply_when, body, variants, manifest, digest)`
  - `SkillSnapshot(commit, source, digest, skills, files)`
  - `load_registry(files: Mapping[str, str], *, commit: str, source: str = "working-tree") -> SkillSnapshot`
  - `read_registry_files(root: Path) -> dict[str, str]`

- [x] **Step 1: Write failing validation tests**

```python
# tests/test_skill_registry.py
import hashlib
import json

import pytest

from agentevo.skill_registry import RegistryError, load_registry


def manifest(**changes):
    value = {
        "schema_version": 1,
        "id": "python-web-app",
        "name": "Python web app",
        "version": "1.0.0",
        "status": "active",
        "summary": "Build a local Python web app.",
        "owners": ["engineer"],
        "task_families": ["goal_task"],
        "tools": ["write_file"],
        "applies_when": ["A local web app is requested."],
        "does_not_apply_when": ["A hosted product is required."],
        "variants": [],
        "provenance": {
            "source_skills": [],
            "experiments": [],
            "evidence": [],
        },
        "improvements": [],
    }
    value.update(changes)
    return value


def files(value=None):
    value = value or manifest()
    return {
        "skills/software/python-web-app/manifest.json":
            json.dumps(value),
        "skills/software/python-web-app/SKILL.md":
            "# Python web app\n\nUse the standard library.\n",
        "skills/software/python-web-app/evals/cases.json":
            json.dumps({"schema_version": 1, "cases": [
                {"id": "local-start", "description": "The app starts locally."}
            ]}),
    }


def test_load_registry_creates_stable_checksum():
    first = load_registry(files(), commit="abc")
    second = load_registry(dict(reversed(list(files().items()))), commit="abc")
    assert first.digest == second.digest
    assert first.commit == "abc"
    assert first.skills[0].id == "python-web-app"


@pytest.mark.parametrize("change", [
    {"id": "Upper_Case"},
    {"version": "one"},
    {"status": "enabled"},
    {"owners": []},
    {"unknown": True},
])
def test_invalid_manifest_rejected(change):
    with pytest.raises(RegistryError):
        load_registry(files(manifest(**change)), commit="abc")


def test_directory_id_mismatch_rejected():
    value = files()
    value["skills/software/other/manifest.json"] = value.pop(
        "skills/software/python-web-app/manifest.json"
    )
    with pytest.raises(RegistryError, match="directory"):
        load_registry(value, commit="abc")


def test_active_skill_requires_eval_file():
    value = files()
    del value["skills/software/python-web-app/evals/cases.json"]
    with pytest.raises(RegistryError, match="evaluation"):
        load_registry(value, commit="abc")
```

- [x] **Step 2: Run tests and verify failure**

Run:

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest tests/test_skill_registry.py -q -p no:cacheprovider
```

Expected: collection fails because `agentevo.skill_registry` does not exist.

- [x] **Step 3: Implement the registry data model and validator**

Use a strict `MANIFEST_SCHEMA` covering every manifest field in the spec. Required properties are:

```text
schema_version, id, name, version, status, summary, owners,
task_families, tools, applies_when, does_not_apply_when,
variants, provenance
```

Enforce these invariants:

```python
SAFE_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?$")
```

- every file path starts with `skills/` and is normalized POSIX;
- exactly one `SKILL.md` and one `manifest.json` per capability;
- manifest ID equals the capability directory name;
- global IDs are unique;
- `active` capabilities require nonempty `evals/cases.json`;
- each referenced variant file exists under that capability;
- provenance values are lists of strings;
- snapshot digest is SHA-256 over sorted `(relative_path, sha256(content))` pairs;
- unknown manifest keys and schema versions are rejected.

`read_registry_files(root)` reads only `skills/**`, rejects symlinks, and returns UTF-8 text.

- [x] **Step 4: Run focused tests**

Run:

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest tests/test_skill_registry.py -q -p no:cacheprovider
```

Expected: all registry validation tests pass.

- [x] **Step 5: Commit**

```bash
git add src/agentevo/skill_registry.py tests/test_skill_registry.py
git commit -m "feat(skills): validate canonical skill snapshots"
```

---

### Task 2: Catalog filtering, variants and relevant-skill retrieval

**Files:**
- Modify: `src/agentevo/skill_registry.py`
- Modify: `tests/test_skill_registry.py`

**Interfaces:**
- Consumes: `SkillSnapshot`.
- Produces:
  - `SkillMatch(skill_id, variant, body, score)`
  - `SkillSnapshot.catalog(*, task_family=None, tools=None, model=None) -> list[dict]`
  - `SkillSnapshot.retrieve(task_description, *, task_family, tools, model, k=3) -> list[SkillMatch]`

- [x] **Step 1: Add failing tests for variants and filtering**

```python
def variant_files():
    value = manifest(variants=[{
        "id": "hkgai-native",
        "path": "variants/hkgai-native.md",
        "models": ["t2_hkgai-v3_fp8_1m_e7"],
        "tools": ["write_file"],
    }])
    rows = files(value)
    rows["skills/software/python-web-app/variants/hkgai-native.md"] = (
        "Use native function calls.\n"
    )
    return rows


def test_retrieve_selects_compatible_variant_and_skips_irrelevant_skill():
    snapshot = load_registry(variant_files(), commit="abc")
    match = snapshot.retrieve(
        "Build a local Python web app",
        task_family="goal_task",
        tools={"write_file"},
        model="t2_hkgai-v3_fp8_1m_e7",
    )[0]
    assert match.skill_id == "python-web-app"
    assert match.variant == "hkgai-native"
    assert "native function calls" in match.body
    assert snapshot.retrieve(
        "Write an unrelated poem",
        task_family="goal_task",
        tools={"write_file"},
        model="other",
    ) == []
```

- [x] **Step 2: Verify new tests fail**

Run:

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest tests/test_skill_registry.py -q -p no:cacheprovider
```

Expected: missing retrieval/variant methods or empty output.

- [x] **Step 3: Implement filtering and retrieval**

`catalog()` returns compact dictionaries containing only:

```text
id, name, summary, task_families, applies_when, variant_ids
```

Filtering rules:

- only `active` skills;
- requested task family must be listed;
- requested tools must contain all manifest tools;
- a variant matches when its model list is empty or contains the model and its tools are available;
- choose matching variants by sorted variant ID;
- an incompatible base skill is omitted because it would not be safely applicable.

`retrieve()` obtains the filtered catalog, concatenates:

```python
query = f"{task_family} {task_description}"
document = f"{summary}\n{body}\n" + "\n".join(applies_when)
```

Reuse `memory._cosine_scores` for transparent TF-IDF scoring, drop zero scores, sort by descending score then skill ID, and cap at `k`.

- [x] **Step 4: Run focused and memory regression tests**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_skill_registry.py tests/test_memory.py tests/test_evolution.py \
  -q -p no:cacheprovider
```

Expected: all pass.

- [x] **Step 5: Commit**

```bash
git add src/agentevo/skill_registry.py tests/test_skill_registry.py
git commit -m "feat(skills): retrieve compatible capability variants"
```

---

### Task 3: Immutable Git source and last-known-good snapshot cache

**Files:**
- Create: `src/agentevo/skill_sync.py`
- Create: `harness/skills_sync.py`
- Create: `tests/test_skill_sync.py`

**Interfaces:**
- Consumes: Git repository and canonical `skills/` tree.
- Produces:
  - `SkillSyncManager(repo_root, cache_dir, *, remote="origin", branch="main", min_interval_seconds=60, clock=time.monotonic)`
  - `sync(*, force=False) -> dict`
  - `current() -> SkillSnapshot | None`
  - `status() -> dict`
  - CLI actions `sync` and `status`.

- [x] **Step 1: Write failing sync/cache tests**

```python
def write_skill(root: Path, value: str):
    directory = root / "skills/software/python-web-app"
    (directory / "evals").mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        f"# Python web app\n\nvalue={value}\n", encoding="utf-8"
    )
    (directory / "manifest.json").write_text(
        json.dumps(manifest()), encoding="utf-8"
    )
    (directory / "evals/cases.json").write_text(
        json.dumps({"schema_version": 1, "cases": [
            {"id": "local-start", "description": "The app starts locally."}
        ]}),
        encoding="utf-8",
    )


def make_git_repo(root: Path):
    root.mkdir()
    run = lambda *args: subprocess.run(
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True,
    )
    run("init")
    run("config", "user.email", "test@example.com")
    run("config", "user.name", "Test")
    write_skill(root, "one")
    run("add", "skills")
    run("commit", "-m", "one")
    return root


def test_sync_reads_commit_without_modifying_worktree(tmp_path):
    repo = make_git_repo(tmp_path / "repo")
    before = (repo / "skills/software/python-web-app/SKILL.md").read_text()
    manager = SkillSyncManager(repo, tmp_path / "cache", remote="", branch="HEAD")
    state = manager.sync(force=True)
    assert state["commit"]
    assert manager.current().skills[0].id == "python-web-app"
    assert (repo / "skills/software/python-web-app/SKILL.md").read_text() == before


def test_failed_refresh_uses_last_known_good(tmp_path, monkeypatch):
    repo = make_git_repo(tmp_path / "repo")
    manager = SkillSyncManager(repo, tmp_path / "cache", remote="", branch="HEAD")
    manager.sync(force=True)
    commit = manager.current().commit
    monkeypatch.setattr(manager, "_read_ref", lambda: (_ for _ in ()).throw(
        RuntimeError("offline")
    ))
    state = manager.sync(force=True)
    assert state["commit"] == commit
    assert state["error_type"] == "RuntimeError"
```

- [x] **Step 2: Verify tests fail**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest tests/test_skill_sync.py -q -p no:cacheprovider
```

Expected: import failure for `agentevo.skill_sync`.

- [x] **Step 3: Implement Git-object synchronization**

Git command helper:

```python
def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return completed.stdout.strip()
```

When `remote` is nonempty:

```text
git fetch --quiet <remote> <branch>
ref = refs/remotes/<remote>/<branch>
```

When `remote` is empty:

```text
ref = branch
```

Resolve with `git rev-parse ref`. Read registry text from Git objects:

```text
git ls-tree -r --name-only <commit> skills
git show <commit>:<path>
```

Install the snapshot atomically at `<cache_dir>/current.json` using a temporary file and `os.replace`. Store `loaded_at_monotonic`, commit, source, digest and registry file contents. On any fetch/validation failure:

- keep the cache unchanged;
- return current snapshot identity;
- include `error_type` and `error`.

`harness/skills_sync.py` exposes the same operations through `argparse`.

- [x] **Step 4: Run sync tests and CLI smoke tests**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest tests/test_skill_sync.py -q -p no:cacheprovider
/opt/homebrew/anaconda3/envs/agentevo/bin/python harness/skills_sync.py --help
```

Expected: tests pass and help exits `0`.

- [x] **Step 5: Commit**

```bash
git add src/agentevo/skill_sync.py harness/skills_sync.py tests/test_skill_sync.py
git commit -m "feat(skills): cache immutable git registry snapshots"
```

---

### Task 4: Inject pinned canonical skills into planner and workers

**Files:**
- Modify: `src/agentevo/agent.py`
- Modify: `src/agentevo/scenario.py`
- Modify: `src/agentevo/goals.py`
- Modify: `tests/test_agent.py`
- Modify: `tests/test_goals.py`

**Interfaces:**
- Consumes: `SkillSnapshot.retrieve()` and `.catalog()`.
- Produces:
  - `Agent(skill_snapshot: SkillSnapshot | None = None)`
  - `AgentResult.registry_skills: list[dict]`
  - `Scenario.skill_snapshot`
  - `build_scenario(..., skill_snapshot=None)`
  - goal artifact `skill-snapshot.json`

- [x] **Step 1: Write failing prompt and result tests**

```python
def test_agent_injects_only_relevant_canonical_skill(tmp_path):
    snapshot = load_registry(variant_files(), commit="abc")
    llm = ScriptedLLM([_write("out.txt", "x"), _final()])
    agent = Agent(
        "tester", llm, Workspace("tester", tmp_path / "ws"),
        skill_snapshot=snapshot,
    )
    result = agent.run(
        task_id="t", task_family="goal_task",
        description="Build a local Python web app",
        verify=_verify_wrote("out.txt"),
    )
    prompt = llm.calls[0][0].content
    assert "Shared capability skills at commit abc" in prompt
    assert "Use native function calls" in prompt
    assert result.registry_skills == [{
        "skill_id": "python-web-app",
        "variant": "hkgai-native",
    }]
```

- [x] **Step 2: Verify failure**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_agent.py::test_agent_injects_only_relevant_canonical_skill \
  -q -p no:cacheprovider
```

Expected: `Agent` does not accept `skill_snapshot`.

- [x] **Step 3: Integrate snapshot into Agent and Scenario**

In `Agent.__init__`, store `self.skill_snapshot = skill_snapshot`.

In `Agent.run`, before `_initial_messages`:

```python
registry_matches = (
    self.skill_snapshot.retrieve(
        description,
        task_family=task_family,
        tools=set(self.tools.names()),
        model=getattr(self.llm, "model", ""),
        k=recall_k,
    )
    if self.skill_snapshot is not None
    else []
)
```

Pass a rendered block to `_initial_messages`. Its heading must be:

```text
Shared capability skills at commit <commit>:
```

Label every entry with capability ID and variant. Treat it as shared instructions but never let it override the base safety contract.

Add `registry_skills` to `AgentResult` with default empty list.

Add `skill_snapshot` to `Scenario`, `build_scenario`, and every Agent construction.

In `goals._run_goal`, before planning:

```python
if scenario.skill_snapshot is not None:
    save("skill-snapshot.json", {
        "commit": scenario.skill_snapshot.commit,
        "digest": scenario.skill_snapshot.digest,
        "catalog": scenario.skill_snapshot.catalog(),
    })
    emit(
        "skill_snapshot_selected",
        f"共享 Skill 固定在 commit {scenario.skill_snapshot.commit[:12]}。",
        commit=scenario.skill_snapshot.commit,
    )
```

Add the compact catalog to the Lead planning payload under `shared_skills`.

- [x] **Step 4: Run agent/goal/scenario regressions**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_agent.py tests/test_goals.py tests/test_supervisor.py \
  -q -p no:cacheprovider
```

Expected: all pass; concurrency tests are skipped by their existing conditions.

- [x] **Step 5: Commit**

```bash
git add src/agentevo/agent.py src/agentevo/scenario.py src/agentevo/goals.py \
  tests/test_agent.py tests/test_goals.py
git commit -m "feat(skills): inject pinned capability skills into runs"
```

---

### Task 5: Group pinning and workbench synchronization

**Files:**
- Modify: `src/agentevo/groups.py`
- Modify: `src/agentevo/web.py`
- Modify: `src/agentevo/workbench.html`
- Modify: `harness/run_groups.py`
- Modify: `tests/test_groups.py`
- Modify: `tests/test_group_web.py`

**Interfaces:**
- Consumes: `SkillSyncManager`.
- Produces:
  - `GroupService(..., skill_sync=None)`
  - `skills_status() -> dict`
  - `sync_skills(force: bool = True) -> dict`
  - web actions `skills_status` and `sync_skills`
  - group field `skill_registry_commit`.

- [x] **Step 1: Write failing group pinning and API tests**

```python
class FakeSkillSync:
    def __init__(self, snapshot):
        self.snapshot = snapshot
    def sync(self, *, force=False):
        return {"commit": self.snapshot.commit, "count": len(self.snapshot.skills)}
    def current(self):
        return self.snapshot
    def status(self):
        return {"commit": self.snapshot.commit, "count": len(self.snapshot.skills)}


def assert_pinned_snapshot(scenario, commit):
    assert scenario.skill_snapshot is not None
    assert scenario.skill_snapshot.commit == commit
    return SimpleNamespace(outcome="success", directory=str(scenario.base_dir))


def test_group_pins_registry_commit_before_execution(tmp_path, monkeypatch):
    snapshot = load_registry(files(), commit="pinned-sha")
    monkeypatch.setattr(
        Scenario, "run_goal",
        lambda self, *a, **k: assert_pinned_snapshot(self, "pinned-sha"),
    )
    with GroupService(
        tmp_path, model_factory=lambda *a: ScriptedLLM([]),
        skill_sync=FakeSkillSync(snapshot),
    ) as service:
        group = service.create_group("task", members=["engineer"])
        service.start(group["id"]).result(timeout=10)
        assert service.get_group(group["id"])["skill_registry_commit"] == "pinned-sha"
```

Add web assertions:

```python
assert call("skills_status")["commit"] == "pinned-sha"
assert call("sync_skills")["commit"] == "pinned-sha"
```

- [x] **Step 2: Verify tests fail**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_groups.py tests/test_group_web.py -q -p no:cacheprovider
```

Expected: unexpected `skill_sync` argument and unknown web actions.

- [x] **Step 3: Integrate GroupService and web API**

`GroupService.__init__` accepts `skill_sync=None`.

`start()`:

1. obtain `snapshot = self.skill_sync.current()` after `sync(force=False)`;
2. when present, persist `skill_registry_commit` and digest in group metadata before queuing;
3. save that same snapshot in `Runtime` so `_run` passes it to `build_scenario`;
4. never resolve a newer snapshot inside `_run`.

Add methods:

```python
def skills_status(self):
    if self.skill_sync is None:
        return {"enabled": False, "commit": None, "count": 0}
    return {"enabled": True, **self.skill_sync.status()}

def sync_skills(self, force=True):
    if type(force) is not bool:
        raise ValueError("force must be boolean")
    if self.skill_sync is None:
        return self.skills_status()
    state = self.skill_sync.sync(force=force)
    return {"enabled": True, **state}
```

Map actions in `web.dispatch`. In `harness/run_groups.py`, construct:

```python
SkillSyncManager(
    repo_root=Path(__file__).resolve().parents[1],
    cache_dir=args.root / "skill-library",
    remote=args.skills_remote,
    branch=args.skills_branch,
)
```

Add CLI arguments `--skills-remote` default `origin` and `--skills-branch` default `main`.

Update the workbench header with:

- visible commit/skill count;
- `Sync skills` button;
- error text when the last fetch failed.

The sync button calls the new web action and refreshes the status. It must not start a task.

- [x] **Step 4: Run group and web regressions**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_groups.py tests/test_group_web.py tests/test_group_interaction.py \
  -q -p no:cacheprovider
```

Expected: all pass.

- [x] **Step 5: Commit**

```bash
git add src/agentevo/groups.py src/agentevo/web.py src/agentevo/workbench.html \
  harness/run_groups.py tests/test_groups.py tests/test_group_web.py
git commit -m "feat(workbench): pin and sync shared skill snapshots"
```

---

### Task 6: Runtime feedback linked to skill commit and variant

**Files:**
- Modify: `src/agentevo/skill_registry.py`
- Modify: `src/agentevo/agent.py`
- Modify: `src/agentevo/scenario.py`
- Modify: `src/agentevo/groups.py`
- Create: `tests/test_skill_feedback.py`

**Interfaces:**
- Consumes: `AgentResult.registry_skills`, `SkillSnapshot.commit`.
- Produces:
  - `SkillFeedbackStore(path)`
  - `record(skill_id, *, variant, registry_commit, task_family, task_id, used, success, failure_class=None)`
  - append-only `skill_feedback.jsonl`.

- [x] **Step 1: Write failing feedback test**

```python
def test_canonical_feedback_records_commit_and_variant(tmp_path):
    store = SkillFeedbackStore(tmp_path / "skills-feedback.jsonl")
    row = store.record(
        "python-web-app",
        variant="hkgai-native",
        registry_commit="abc",
        task_family="goal_task",
        task_id="task_001",
        used=True,
        success=False,
        failure_class="verification_failed",
    )
    assert row["registry_commit"] == "abc"
    assert row["variant"] == "hkgai-native"
    assert json.loads((tmp_path / "skills-feedback.jsonl").read_text())[
        "used"
    ] is True
```

- [x] **Step 2: Verify failure**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_skill_feedback.py -q -p no:cacheprovider
```

Expected: import failure for `SkillFeedbackStore`.

- [x] **Step 3: Implement append-only feedback**

Use `journal.append_line` and enforce:

- nonempty portable skill ID;
- registry commit is a nonempty string;
- boolean `used` and `success`;
- one JSON object appended and fsynced per call;
- no canonical file is modified.

Pass a `SkillFeedbackStore` through `build_scenario` to Agent. After verification:

```python
for item in registry_matches:
    skill_feedback.record(
        item.skill_id,
        variant=item.variant,
        registry_commit=self.skill_snapshot.commit,
        task_family=task_family,
        task_id=task_id,
        used=True,
        success=result.outcome == "success",
        failure_class=None if result.outcome == "success" else "task_failed",
    )
```

`GroupService` uses `<root>/skill-library/feedback.jsonl`.

- [x] **Step 4: Run feedback and memory regressions**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_skill_feedback.py tests/test_agent.py tests/test_memory.py \
  -q -p no:cacheprovider
```

Expected: all pass.

- [x] **Step 5: Commit**

```bash
git add src/agentevo/skill_registry.py src/agentevo/agent.py \
  src/agentevo/scenario.py src/agentevo/groups.py tests/test_skill_feedback.py
git commit -m "feat(skills): record pinned capability feedback"
```

---

### Task 7: Duplicate detection, merge proposal and merge gate

**Files:**
- Create: `harness/skills_admin.py`
- Create: `tests/test_skills_admin.py`

**Interfaces:**
- Consumes: `SkillSnapshot`.
- Produces:
  - `find_duplicate_groups(snapshot, threshold=0.65) -> list[list[str]]`
  - `validate_merge(snapshot, merged: CapabilitySkill) -> list[str]`
  - `render_merge_draft(snapshot, skill_ids: list[str]) -> dict[str,str]`
  - CLI `validate`, `find-duplicates`, `merge-draft`.

- [x] **Step 1: Write failing duplicate and merge-gate tests**

```python
def add_capability(rows, capability_id, summary):
    value = manifest(id=capability_id, summary=summary)
    prefix = f"skills/software/{capability_id}"
    rows[f"{prefix}/manifest.json"] = json.dumps(value)
    rows[f"{prefix}/SKILL.md"] = (
        "# Local web app\n\nBuild a Python web application without dependencies.\n"
    )
    rows[f"{prefix}/evals/cases.json"] = json.dumps({
        "schema_version": 1,
        "cases": [
            {"id": "local-start", "description": "The app starts locally."}
        ],
    })


def load_two_web_skill_fixture():
    rows = {}
    add_capability(
        rows, "python-web-app", "Build a Python standard-library web app."
    )
    add_capability(
        rows, "stdlib-booking-app", "Build a dependency-free browser app."
    )
    return load_registry(rows, commit="fixture")


def load_merged_skill(
    *, source_skills, eval_cases, improvements
):
    value = manifest(
        id="merged-web-app",
        provenance={
            "source_skills": source_skills,
            "experiments": [],
            "evidence": [],
        },
        improvements=improvements,
    )
    rows = {}
    prefix = "skills/software/merged-web-app"
    rows[f"{prefix}/manifest.json"] = json.dumps(value)
    rows[f"{prefix}/SKILL.md"] = "# Merged web app\n\nBuild and verify locally.\n"
    rows[f"{prefix}/evals/cases.json"] = json.dumps({
        "schema_version": 1,
        "cases": [
            {"id": item, "description": "Preserved case."}
            for item in eval_cases
        ],
    })
    return load_registry(rows, commit="fixture").skills[0]


def test_similar_capabilities_are_grouped():
    snapshot = load_two_web_skill_fixture()
    groups = find_duplicate_groups(snapshot, threshold=0.65)
    assert {skill for group in groups for skill in group} == {
        "python-web-app", "stdlib-booking-app"
    }


def test_merge_must_preserve_eval_cases_and_declare_improvement():
    snapshot = load_two_web_skill_fixture()
    merged = load_merged_skill(
        source_skills=["python-web-app", "stdlib-booking-app"],
        eval_cases=["local-start"],
        improvements=[],
    )
    with pytest.raises(RegistryError, match="improvement"):
        validate_merge(snapshot, merged)


def test_merge_draft_does_not_modify_registry(tmp_path):
    snapshot = load_two_web_skill_fixture()
    before = snapshot.digest
    files = render_merge_draft(snapshot, ["python-web-app", "stdlib-booking-app"])
    assert any(path.endswith("SKILL.md") for path in files)
    assert snapshot.digest == before
```

- [x] **Step 2: Verify failure**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_skills_admin.py -q -p no:cacheprovider
```

Expected: missing admin functions.

- [x] **Step 3: Implement admin operations**

Duplicate scoring uses the same TF-IDF cosine helper over:

```python
summary + "\n" + body + "\n" + applies_when
```

Cluster pairs above the configured threshold with deterministic connected
components.

`validate_merge` requires:

- every `provenance.source_skills` ID exists;
- merged eval case IDs cover the union of source case IDs;
- `manifest["improvements"]` is a nonempty list;
- every improvement names one accepted category:
  `steps`, `context`, `failure_coverage`, `safety`, `applicability`;
- merged ID does not collide with a non-source skill.

`render_merge_draft` writes a candidate directory under an explicit output
path supplied by the caller. It:

- unions owners, task families, tools and applicability;
- records all source IDs in provenance;
- combines unique body paragraphs with source headings;
- copies case metadata into a superset candidate;
- leaves semantic consolidation to the human reviewer;
- never writes under canonical `skills/` unless the operator explicitly
  chooses it as a PR working tree.

- [x] **Step 4: Run admin tests and CLI smoke test**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_skills_admin.py -q -p no:cacheprovider
/opt/homebrew/anaconda3/envs/agentevo/bin/python harness/skills_admin.py --help
```

Expected: tests pass and help exits `0`.

- [x] **Step 5: Commit**

```bash
git add harness/skills_admin.py tests/test_skills_admin.py
git commit -m "feat(skills): generate evidence-gated merge proposals"
```

---

### Task 8: Seed skills, documentation and end-to-end verification

**Files:**
- Create: `skills/software/python-stdlib-web-app/SKILL.md`
- Create: `skills/software/python-stdlib-web-app/manifest.json`
- Create: `skills/software/python-stdlib-web-app/evals/cases.json`
- Create: `skills/research/source-backed-report/SKILL.md`
- Create: `skills/research/source-backed-report/manifest.json`
- Create: `skills/research/source-backed-report/evals/cases.json`
- Modify: `README.md`
- Modify: `docs/top-level-design.md`
- Modify: `tests/test_e2e.py`

**Interfaces:**
- Consumes all previous tasks.
- Produces a valid canonical seed registry and documented operator workflow.

- [x] **Step 1: Add an end-to-end failing test**

```python
def test_pinned_capability_reaches_agent_and_exported_feedback(tmp_path):
    snapshot = load_registry(
        read_registry_files(ROOT / "skills"),
        commit="seed-sha",
    )
    feedback = SkillFeedbackStore(tmp_path / "feedback.jsonl")
    scenario = build_scenario(
        tmp_path / "run",
        lead_llm=ScriptedLLM([]),
        skill_snapshot=snapshot,
        skill_feedback=feedback,
    )
    assert snapshot.skills
    assert scenario.skill_snapshot.commit == "seed-sha"
    assert all(skill.status == "active" for skill in snapshot.skills)
```

- [x] **Step 2: Verify failure**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_e2e.py::test_pinned_capability_reaches_agent_and_exported_feedback \
  -q -p no:cacheprovider
```

Expected: seed directory missing.

- [x] **Step 3: Add minimal real skills**

`python-stdlib-web-app/SKILL.md`:

```markdown
# Python standard-library web app

## Applies when
Build a local, dependency-free browser app with Python's standard library.

## Method
1. Define the HTTP contract and persistence format before writing handlers.
2. Keep validation in pure functions that can be tested without a server.
3. Start the real server on an ephemeral port for end-to-end checks.
4. Register source, tests, and run instructions as separate artifacts.
5. Verify startup from the assembled project root, not a task-input path.

## Failure modes
- Third-party packages unavailable in the sandbox.
- Tests that resolve paths relative to the task workspace instead of the package.
- Claiming success without an actual HTTP request.
```

`source-backed-report/SKILL.md`:

```markdown
# Source-backed report

## Applies when
Produce a news, fact-check, or research document that depends on public evidence.

## Method
1. State the exact claim or reporting scope.
2. Prefer primary and independent sources; record access dates.
3. Separate confirmed facts, interpretation, and unresolved uncertainty.
4. Stop searching once the source budget is exhausted and draft from evidence.
5. Fact-check every high-risk claim before publication.

## Failure modes
- Treating search snippets as full-text verification.
- Continuing optional searches after the evidence is sufficient.
- Omitting conflicting figures or unsupported quotes.
```

Use valid manifests from the registry schema and deterministic case IDs.

- [x] **Step 4: Document daily operation**

README must document:

```bash
# Validate the canonical library
PYTHONPATH=src /opt/homebrew/anaconda3/envs/agentevo/bin/python \
  harness/skills_admin.py validate --root .

# Sync the workbench cache
PYTHONPATH=src /opt/homebrew/anaconda3/envs/agentevo/bin/python \
  harness/skills_sync.py sync --repo . --cache .agentevo/skill-library

# Inspect likely duplicates
PYTHONPATH=src /opt/homebrew/anaconda3/envs/agentevo/bin/python \
  harness/skills_admin.py find-duplicates --root .
```

Explain:

- startup/new-task/manual sync boundaries;
- commit pinning;
- PR review;
- capability versus playbook;
- variants;
- last-known-good behavior;
- no crash replay.

- [x] **Step 5: Run focused and full verification**

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest \
  tests/test_skill_registry.py tests/test_skill_sync.py \
  tests/test_skill_feedback.py tests/test_skills_admin.py \
  tests/test_agent.py tests/test_groups.py tests/test_group_web.py \
  -q -p no:cacheprovider
```

Expected: focused tests pass.

```bash
/opt/homebrew/anaconda3/envs/agentevo/bin/python -m pytest tests \
  -q -p no:cacheprovider
```

Expected: full suite exits `0`; environment-dependent skips remain.

- [x] **Step 6: Commit**

```bash
git add skills README.md docs/top-level-design.md tests/test_e2e.py
git commit -m "docs(skills): seed and document shared capability registry"
```

---

## Final Verification Checklist

- [x] No canonical file is modified by sync or runtime feedback.
- [x] Workbench status exposes enabled state, active commit, skill count and error.
- [x] Two groups started from the same snapshot record the same commit.
- [x] A newer commit created during an active run is not used by that run.
- [x] Fetch or validation failure preserves the previous snapshot.
- [x] Invalid metadata prevents a snapshot from replacing last-known-good.
- [x] Local playbooks are not present in the canonical catalog.
- [x] Canonical skills appear only as a shortlist in agent prompts.
- [x] Every canonical skill use records commit and variant.
- [x] Merge candidates require source provenance, eval coverage and an improvement.
- [x] PR/human review remains mandatory.
- [x] README has exact commands for validate, sync and duplicate detection.
- [x] Full test suite is green.
