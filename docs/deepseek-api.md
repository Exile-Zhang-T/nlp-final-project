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
| `DEEPSEEK_TIMEOUT_SECONDS` | Client default of 60 seconds |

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

## Structured planning

DeepSeek planning uses JSON object mode and then validates the returned object
against the project's plan schema. This is deliberately less permissive than
trusting provider-side schema enforcement.

## Commands

```bash
python harness/run_groups.py
python harness/run_mid_test.py --skills
python harness/run_eval.py
```

HKGAI remains available:

```bash
python harness/run_groups.py --backend hkgai
python harness/run_mid_test.py --backend hkgai
python harness/run_eval.py --backend hkgai
```
