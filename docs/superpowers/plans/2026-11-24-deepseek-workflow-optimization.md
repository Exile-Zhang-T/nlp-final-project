# DeepSeek Workflow Optimization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add host-side DeepSeek research tools, a no-progress guard, opt-in Skills, and DeepSeek usage observability.

**Architecture:** Keep the current Agent loop. Inject DeepSeek Search and Fetch as host-side tools so Docker remains network-free. Add a pure progress guard around completed tool actions and disable Skill synchronization unless explicitly enabled.

**Tech Stack:** Python 3.11+, httpx, pytest, existing Agent/ToolRegistry/Scenario APIs.

**Spec:** `docs/superpowers/specs/2026-11-24-deepseek-workflow-optimization-design.md`

## Global Constraints

- Do not enable arbitrary Docker networking.
- Do not mix DeepSeek server web tools and function tools in one request.
- Do not inject canonical Skills by default.
- Keep responses bounded so a page cannot consume the task context.
- Preserve existing HKGAI behavior.

### Task 1: DeepSeek Search and Fetch backends

**Files:**
- Create: `src/agentevo/deepseek_research.py`
- Modify: `src/agentevo/tools.py`
- Test: `tests/test_deepseek_research.py`

**Interfaces:**
- Consumes: `resolve_deepseek_api_key()`
- Produces: `SearchHit`, `FetchedPage`, `DeepSeekSearchBackend`, `DeepSeekFetchBackend`

- [ ] Write tests asserting the exact `/v1/tools/search` payload, `need_content=true`, parsing of date/authority/content, `/v1/tools/fetch` payload, response truncation, and query/url caching.
- [ ] Run the new tests and confirm failure because the backends do not exist.
- [ ] Implement the backends with bearer authentication and bounded rendering.
- [ ] Run the new tests and confirm they pass.

### Task 2: Host research tools

**Files:**
- Modify: `src/agentevo/tools.py`
- Modify: `src/agentevo/agent.py`
- Modify: `src/agentevo/scenario.py`
- Modify: `harness/run_mid_test.py`
- Test: `tests/test_tools.py`
- Test: `tests/test_mid_test_harness.py`

**Interfaces:**
- Consumes: `DeepSeekSearchBackend`, `DeepSeekFetchBackend`
- Produces: `fetch_url` tool; `ToolContext.fetch`; `build_scenario(..., fetch=...)`

- [ ] Write a failing test showing `web_search` renders URL/date/summary/content and a successful `fetch_url` returns Markdown content.
- [ ] Write a failing harness test proving injected `llm_factory` runs need no DeepSeek credentials while normal DeepSeek scenarios receive host research backends.
- [ ] Implement `FetchedPage`, `FetchBackend`, `WebFetchTool`, ToolContext propagation, Scenario propagation, and Mid_Test wiring.
- [ ] Run the focused tests and confirm they pass.

### Task 3: No-progress controller

**Files:**
- Create: `src/agentevo/progress.py`
- Modify: `src/agentevo/agent.py`
- Test: `tests/test_progress.py`
- Test: `tests/test_agent.py`

**Interfaces:**
- Produces: `NoProgressController.observe(...) -> "continue" | "nudge" | "stop"`

- [ ] Write failing unit tests for empty search, repeated normalized shell slices, reset on artifact/test progress, one-time nudge, and hard stop.
- [ ] Write a failing Agent integration test proving a repeated tiny-command loop stops early with diagnostics.
- [ ] Implement the controller and integrate it after each tool invocation.
- [ ] Run focused tests and confirm they pass.

### Task 4: Opt-in Skill synchronization

**Files:**
- Modify: `harness/run_groups.py`
- Modify: `README.md`
- Modify: `docs/deepseek-api.md`
- Test: `tests/test_cli.py`

**Interfaces:**
- Produces: `--skills` opt-in workbench flag; default no synchronization.

- [ ] Write a failing parser/factory test proving no Skill manager is built by default and one is built with `--skills`.
- [ ] Implement the flag while keeping `--no-skill-sync` compatible.
- [ ] Run the focused test and confirm it passes.

### Task 5: DeepSeek usage and timeout observability

**Files:**
- Modify: `src/agentevo/llm.py`
- Modify: `src/agentevo/native.py`
- Modify: `tests/test_llm.py`
- Modify: `docs/deepseek-api.md`

**Interfaces:**
- Produces: cache/reasoning usage counters; default timeout 180 seconds.

- [ ] Write failing tests for cache-hit, cache-miss, reasoning tokens, and the 180-second default.
- [ ] Implement parsing in both plain and native request paths.
- [ ] Run focused tests and confirm they pass.

### Task 6: Full verification

**Files:**
- Modify: `CHANGELOG.md`

- [ ] Add the optimization summary to the changelog.
- [ ] Run `python3 -m compileall -q src harness`.
- [ ] Run the complete pytest suite.
- [ ] Run a real DeepSeek Search and Fetch smoke test.
- [ ] Confirm the worktree diff is clean and commit the implementation.

