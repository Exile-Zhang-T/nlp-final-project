# DeepSeek API

DeepSeek is the default model provider. The workbench routes the Lead to
`deepseek-reasoner` for planning and final review, while tool-heavy workers use
`deepseek-chat`.

| Setting | Default |
| --- | --- |
| `DEEPSEEK_API_KEY` | Read from the environment, then `deepseek.local.json` |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` |
| `DEEPSEEK_MODEL` | `deepseek-chat` |
| `DEEPSEEK_LEAD_MODEL` | `deepseek-reasoner` |
| `DEEPSEEK_TIMEOUT_SECONDS` | Client default of 60 seconds |

`deepseek.local.json` is untracked and must contain:

```json
{"api_key": "..."}
```

Do not commit this file. `DEEPSEEK_API_KEY` takes precedence.

## Tool calling

Workers use OpenAI-style native function calls through `/chat/completions`.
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
