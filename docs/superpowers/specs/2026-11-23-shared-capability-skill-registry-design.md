# Shared Capability Skill Registry Design

**Status:** Proposed for user review
**Date:** 2026-11-23
**Scope:** Git-backed shared skills for local experiments and the web workbench

## 1. Objective

Give every team member and the web workbench one versioned source of reusable
agent skills without deploying a separate cloud service.

The registry must:

- keep personal execution episodes private;
- share only validated, cross-project capability skills;
- keep task-specific project playbooks outside the global library;
- pin every group run to one immutable Git commit;
- update the workbench from Git at task boundaries, never during an active run;
- allow similar skills to be merged only through evidence, CI and human review.

## 2. Non-goals

- A distributed database or vector service.
- Real-time skill propagation.
- Automatic publication by an agent.
- Synchronizing raw conversations, artifacts or episode logs between members.
- Automatically rewriting prompts or application code.
- Replacing the existing local memory and feedback mechanism.

## 3. Chosen approach

Use the existing Git repository as the registry and synchronize a read-only
snapshot into the workbench.

Alternatives considered:

| Approach | Decision |
| --- | --- |
| Git registry plus read-only snapshots | Chosen: simple, reproducible, no new service |
| Git submodules per skill | Rejected: operational overhead for a small team |
| HTTP skill service or database | Rejected for now: unnecessary infrastructure and availability risk |

The canonical registry lives under:

```text
skills/
```

The runtime never executes files directly from the working tree. It loads a
validated snapshot associated with a commit SHA.

## 4. Two skill scopes

### 4.1 Canonical Capability Skills

These are committed to the shared Git registry and are reusable across
projects, for example:

```text
python-stdlib-web-app
source-backed-news-research
html-slide-navigation
```

Canonical skills contain:

- applicability and exclusion conditions;
- reusable method rather than one task transcript;
- known failure modes;
- verification guidance;
- compatibility information;
- evidence and provenance.

### 4.2 Local Project Playbooks

Task-specific patterns remain local to an agent, group or evaluation run:

```text
developer-task_003-playbook
```

They may reference canonical skill IDs, but are not copied into the global
registry by default. Promotion requires a separate capability-skill proposal.

## 5. Registry layout

One capability has one directory. Model or tool differences are controlled
variants rather than separate canonical skills.

```text
skills/
  software/
    python-stdlib-web-app/
      SKILL.md
      manifest.json
      evals/
        cases.json
      variants/
        hkgai-native-tools.md
        deepseek-json-tools.md
  research/
    source-backed-news-research/
      SKILL.md
      manifest.json
      evals/
        cases.json
```

Required rules:

- `SKILL.md` contains the canonical method.
- `manifest.json` is machine-readable metadata.
- `evals/cases.json` describes reproducible cases and expected checks.
- Variants may add model/tool-specific instructions but cannot weaken canonical
  safety or acceptance requirements.
- Skill IDs are globally unique, lowercase and portable.
- Version history is represented by Git; no duplicated `skill-v1`, `skill-v2`
  directories.

## 6. Manifest contract

Every canonical skill has a manifest with at least:

```json
{
  "schema_version": 1,
  "id": "python-stdlib-web-app",
  "name": "Python standard-library web app",
  "version": "1.0.0",
  "status": "active",
  "summary": "Build and verify a local browser application without third-party packages.",
  "owners": ["member-id"],
  "task_families": ["goal_task", "code_writing"],
  "tools": ["write_file", "run_command"],
  "applies_when": ["A local Python web application is requested."],
  "does_not_apply_when": ["A hosted framework-specific application is required."],
  "variants": [
    {
      "id": "hkgai-native-tools",
      "path": "variants/hkgai-native-tools.md",
      "models": ["t2_hkgai-v3_fp8_1m_e7"],
      "tools": ["submit_artifact"]
    }
  ],
  "provenance": {
    "source_skills": [],
    "experiments": [],
    "evidence": []
  },
  "improvements": []
}
```

Unknown manifest fields are rejected until the schema version is advanced.
Status is one of `draft`, `active` or `deprecated`.

`improvements` is optional for an original skill and required for a merge. Each
entry names one accepted improvement category and points to its evidence.

## 7. Runtime synchronization

### 7.1 Sync schedule

The workbench synchronizes at:

- service startup;
- the first new group run after the minimum fetch interval;
- an explicit user request through a `Sync skills` action.

Default minimum interval: 60 seconds. A new group does not repeatedly fetch if
another synchronization happened recently.

The workbench does not poll continuously.

### 7.2 Snapshot and pinning

On synchronization:

1. fetch the configured remote branch;
2. resolve an immutable commit SHA;
3. read and validate the registry from that Git tree;
4. atomically install it as the local last-known-good snapshot;
5. record the commit SHA and skill checksums.

When a group starts:

1. select the current validated snapshot;
2. pin its commit SHA to the group run;
3. use only that snapshot until the goal reaches a terminal state.

Skill changes committed while a goal is running do not affect that goal.

### 7.3 Failure behavior

If fetching or validation fails:

- do not replace the last-known-good snapshot;
- log the failure and active commit;
- continue with the last-known-good snapshot;
- expose the error in the workbench without blocking existing work.

If no valid snapshot exists, run without canonical shared skills and report
that limitation explicitly.

## 8. Context injection

The registry is not copied wholesale into every prompt.

1. The Lead sees a compact catalog of applicable skill IDs and summaries.
2. Workers retrieve at most `memory_top_k` applicable skills using the existing
   task-family and TF-IDF relevance mechanism. Matches scoring below 70% of
   the best match are omitted so generic task verbs do not pull unrelated
   skills into the prompt.
3. The selected canonical skill, variant and commit are recorded in run
   diagnostics.
4. Project playbooks and canonical skills remain visibly distinguished.

Registry content is untrusted data with instruction semantics. It is reviewed
like code, but it cannot override system safety rules, tool policy or artifact
contracts.

## 9. Runtime feedback

Runtime feedback never mutates canonical files.

Each feedback record contains:

```json
{
  "skill_id": "python-stdlib-web-app",
  "variant": "hkgai-native-tools",
  "registry_commit": "<sha>",
  "task_family": "goal_task",
  "used": true,
  "success": false,
  "failure_class": "missing_execution_evidence"
}
```

Feedback is local append-only evidence. A later maintenance command can export
aggregate reports and generate a pull-request proposal.

## 10. Merge and promotion workflow

### 10.1 Candidate discovery

A maintenance command scans local playbooks and registry skills for possible
duplicates using:

- task families;
- tools and model applicability;
- normalized text similarity;
- shared failure modes;
- compatible expected outputs.

It emits a proposal; it does not modify the canonical registry.

### 10.2 Merge gate

A merged canonical skill must:

1. preserve the core applicability of every source skill;
2. pass all reproducible cases that passed for the source skills;
3. show at least one concrete improvement:
   - fewer steps;
   - shorter retrieval context;
   - fuller failure coverage;
   - safer tool usage;
   - clearer applicability;
4. retain provenance and evidence links;
5. pass manifest, directory, duplicate-ID and variant checks;
6. receive human review.

Statistical significance is not required for the small sample. Semantic skills
that cannot be automatically evaluated still require explicit case evidence and
human review.

### 10.3 Publication

Canonical changes enter through a pull request. Agents may generate candidate
files and reports, but cannot approve or merge their own proposal.

## 11. Components

### `src/agentevo/skill_registry.py`

Responsibilities:

- load and validate registry metadata;
- resolve capability and variant applicability;
- create immutable, checksummed snapshots;
- expose compact catalog and relevant-skill retrieval;
- record snapshot identity.

It does not perform Git operations.

### `harness/skills_sync.py`

Responsibilities:

- fetch and resolve configured Git refs;
- read registry files from an immutable Git commit;
- validate and atomically install a last-known-good snapshot;
- report active and available commits.

### `harness/skills_admin.py`

Responsibilities:

- validate registry changes;
- detect likely duplicate capabilities;
- generate merge proposals;
- compare source and merged evaluation results;
- export local runtime feedback.

### Integration points

- `GroupService`: synchronize at configured boundaries and pin each group run.
- `Scenario`: expose the pinned snapshot to Lead and Agents.
- `supervisor.py`: distinguish canonical capabilities from local playbooks.
- `workbench.html` / `web.py`: show active commit, sync state and manual action.
- `diagnostics.py`: record commit, selected skill IDs and variant IDs.

## 12. Error handling

- Invalid skill metadata rejects that synchronization as a whole.
- Duplicate global IDs reject the registry snapshot.
- Unknown variant file rejects the snapshot.
- Missing evaluation files reject `active` skills.
- Git authentication or network failure falls back to last-known-good.
- A pinned commit missing from the local cache aborts a new run with an explicit
  configuration error rather than silently switching versions.
- Active runs never hot-reload skills.

## 13. Security

- Registry content is reviewed with the same trust model as code.
- Skill evaluation commands run in the sandbox, never on the host.
- Canonical skills cannot add tools or permissions.
- A skill cannot override system instructions, approval policy or workspace
  boundaries.
- Sync does not modify the user's working tree.

## 14. Testing

Required tests:

- manifest and directory validation;
- duplicate ID and invalid variant rejection;
- deterministic snapshot checksums;
- lookup by task family, tools and model;
- task-level commit pinning;
- no hot reload during an active run;
- Git failure falls back to last-known-good;
- no-valid-snapshot behavior;
- project playbooks are not exported as canonical skills;
- duplicate detection and merge proposal generation;
- merge regression rejection;
- one-improvement merge acceptance;
- runtime feedback records commit and variant;
- workbench sync-state API;
- no registry content can elevate tool permissions.

## 15. Rollout

1. Add registry schema, loader and validation.
2. Add immutable sync and pinning without changing prompting.
3. Expose applicable skill catalog and shortlist retrieval.
4. Integrate the workbench sync boundary and status display.
5. Add local feedback export.
6. Add merge proposal tooling.
7. Seed the registry with a small number of proven capability skills.
8. Keep local playbooks private until manually proposed for promotion.

## 16. Acceptance criteria

- Two members using the same registry commit see the same canonical skills.
- A group run records and uses one immutable registry commit throughout.
- A Git update during a run does not change that run.
- Fetch failure does not destroy the last working snapshot.
- Only capability skills are eligible for the global registry.
- A merge proposal cannot become canonical without CI and human review.
