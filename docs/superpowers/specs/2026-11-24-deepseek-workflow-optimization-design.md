# DeepSeek Workflow Optimization Design

## Goal

Improve reliable task completion for the DeepSeek `deepseek-flash` workflow
without replacing the existing Agent, Docker, memory, or Skill systems.

## Evidence

The three-scenario Mid_Test run at commit `83f134e` completed zero scenarios:

- Software implementation passed host checks, but QA exhausted 60 steps while
  repeatedly inspecting tiny fragments instead of submitting one verification
  harness.
- News and securities research failed because local search returned no results
  and Docker could not resolve external hosts.
- The existing Skill registry was enabled even though the prior comparison
  showed it reduced DeepSeek completion from 3/6 to 1/6.

The DeepSeek API itself remained operational. The failures came from tool
access, progress control, and an input context that encouraged lengthy loops.

## P0 Scope

### 1. Host-side DeepSeek research backends

Use the standalone DeepSeek Search and Fetch APIs on the host:

- `POST /v1/tools/search`
- `POST /v1/tools/fetch`

Search requests use `need_content: true`, producing bounded evidence that
contains URL, publication date when available, authority, summary, and page
content. Fetch requests return Markdown page text.

This avoids activating network access inside Docker. Agents receive
`web_search` and `fetch_url` tools, but those tools call host-side services.

### 2. No-progress controller

Add a pure progress controller to the Agent loop. It classifies each completed
tool action as meaningful or non-progressing.

Non-progress includes:

- failed calls
- repeated normalized command signatures
- `web_search` calls returning no results
- short shell output with no artifact change and no test/success marker

After four consecutive non-progressing calls, inject one corrective nudge.
After eight, stop the task with an explicit `no measurable progress` error.
Meaningful evidence, artifact writes, and successful test output reset the
counter.

### 3. Skill injection is opt-in

The workbench does not synchronize or inject the shared Skill registry unless
the operator explicitly enables it. Mid_Test remains opt-in and the default
DeepSeek baseline runs without canonical Skills.

### 4. DeepSeek efficiency observability

Record cache-hit, cache-miss, and reasoning token counts when returned by the
backend. Raise the default DeepSeek timeout from 60 seconds to 180 seconds for
long thinking requests; transport retries remain bounded.

## Non-goals

- Replacing DeepSeek with another provider
- Introducing more agents
- Automatically trusting newly distilled Skills
- Granting Docker arbitrary internet access
- Changing task acceptance criteria

## Interfaces

- `SearchHit` extends with `summary`, `content`, `date`, `site_name`, and
  `authority`.
- `FetchBackend.fetch(url) -> FetchedPage`.
- `DeepSeekSearchBackend.search(query, limit)` and
  `DeepSeekFetchBackend.fetch(url)` use bearer authentication and bounded
  response rendering.
- `ToolContext.fetch` carries the host fetch backend.
- `NoProgressController.observe(tool, args, ok, output, artifact_changed)`
  returns `continue`, `nudge`, or `stop`.
- `Usage` adds `cache_hit_tokens`, `cache_miss_tokens`, and
  `reasoning_tokens`.

## Error handling

- Search/Fetch HTTP errors remain tool failures and do not crash the agent.
- Repeated empty searches count as non-progress.
- A no-progress stop is recorded in diagnostics and returned as a normal task
  failure.
- Missing DeepSeek credentials do not affect tests using injected search
  backends.

## Verification

- Unit tests cover request payloads, response parsing, output bounds, progress
  reset/nudge/stop behavior, and usage accounting.
- Harness tests prove injected models do not require live search credentials.
- Existing tests remain green.
- A real DeepSeek search/fetch smoke test verifies both APIs.
- A focused Mini scenario verifies that `web_search` obtains live content from
  the host service.

