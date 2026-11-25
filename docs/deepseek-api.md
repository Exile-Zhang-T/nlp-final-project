# DeepSeek API

DeepSeek is the default model provider. The workbench uses the canonical
`deepseek-flash` model for both the Lead and workers. The Lead enables thinking
with `reasoning_effort: "max"` for planning and final review; workers explicitly
disable thinking for fast tool execution.

| Setting | Default |
| --- | --- |
| `DEEPSEEK_API_KEY` | Read from the environment, then `deepseek.local.json` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` |
| `DEEPSEEK_MODEL` | `deepseek-flash` |
| `DEEPSEEK_LEAD_MODEL` | `deepseek-flash` |
| Lead thinking | `{"thinking": {"type": "enabled"}}` |
| Lead reasoning effort | `max` |
| Worker thinking | `{"thinking": {"type": "disabled"}}` |
| `DEEPSEEK_TIMEOUT_SECONDS` | Client default of 180 seconds |
| Goal worker step ceiling | 200 shared across tasks; 60 default per task, 80 maximum |

`deepseek.local.json` is untracked and must contain:

```json
{"api_key": "..."}
```

Do not commit this file. `DEEPSEEK_API_KEY` takes precedence.

## Thinking modes

The provider defaults to thinking mode, so the worker setting is explicit.
`deepseek-flash` supports both modes, and `reasoning_effort: "max"` selects its
highest thinking effort. Thinking mode ignores sampling controls such as
`temperature`, so the Lead request omits them.

When thinking is enabled with native tools, DeepSeek requires the assistant
turn's `reasoning_content` to be returned on every continuation. The model
adapter persists it on the conversation turn and includes it when rebuilding
the OpenAI-format tool history. DeepSeek rejects `tool_choice: "required"` in
thinking mode, so the Lead uses `tool_choice: "auto"`; non-thinking workers
keep `tool_choice: "required"`.

## Tool calling

Workers use OpenAI-style native function calls through `/chat/completions`
with thinking disabled. The Lead can also use native tools while thinking.
The project validates that exactly one known function is returned and validates
its arguments against the local tool schema before execution.

If the provider reports `finish_reason=length`, the runtime treats the reply as
truncated rather than parsing a partial action. The next turn asks for one
bounded `write_file`/`append_file` chunk of at most 6000 characters. If native
tool calls remain invalid, the same worker model falls back to text JSON in
provider JSON-object mode. Optional fields spelled as `null` are normalized
before schema validation; required fields and all type checks remain strict.

Every worker request includes a stable acceptance matrix (`task_XXX:AC-NN`).
Failed reviews may include up to twelve machine-readable findings with an ID,
artifact, location and required change. Research and verification are also
bounded at eight `fetch_url` calls per task; after that the worker must use
saved evidence and submit its report rather than continue re-fetching.

The Agent loop also has a no-progress guard. Four consecutive low-information
calls produce one corrective instruction; eight stop the task with an explicit
`no measurable progress` error. Artifact writes, real test output, and useful
retrieval reset the counter.

## Host-side research

DeepSeek Search and Fetch are called from the host, not from Docker:

- `POST /v1/tools/search` with `need_content=true`
- `POST /v1/tools/fetch`

The tools return bounded URL/date/authority/body evidence. Docker keeps its
default network isolation, so arbitrary shell commands cannot reach the
internet. Mid_Test and the default DeepSeek workbench receive `web_search` and
`fetch_url` backed by these host services.

The standalone Search/Fetch APIs are intentionally used instead of declaring
`deepseek_web_search` in the same request as local function tools. DeepSeek
does not allow those server tools to be mixed with other tools in one request.

## Structured planning

DeepSeek planning uses JSON object mode and then validates the returned object
against the project's plan schema. This is deliberately less permissive than
trusting provider-side schema enforcement.

## Commands

```bash
python harness/run_groups.py
python harness/run_mid_test.py
python harness/run_eval.py
```

The shared Skill registry is opt-in because the current DeepSeek evaluation
showed that unconditional injection reduced completion:

```bash
python harness/run_groups.py --skills
python harness/run_mid_test.py --skills
```

HKGAI remains available:

```bash
python harness/run_groups.py --backend hkgai
python harness/run_mid_test.py --backend hkgai
python harness/run_eval.py --backend hkgai
```
