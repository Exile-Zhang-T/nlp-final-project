# HKGAI course API

This page documents the optional HKGAI backend. DeepSeek is now the default;
select HKGAI with `--backend hkgai`. Use `python harness/run_groups.py --demo`
for the deterministic workbench. The key is stored in the
repository root's `hkgai.local.json` and loaded automatically; no environment
setup is needed on this checkout. Use `--backend mock` for an offline run.
The library's `build_scenario()` and standalone mock demo retain their offline
defaults; the evaluation entry point injects the selected model factory.

| Setting | Default |
| --- | --- |
| `HKGAI_API_KEY` | Optional override of the key in `hkgai.local.json` |
| `HKGAI_BASE_URL` | `https://api1.hkgai.net/v1` |
| `HKGAI_TIMEOUT_SECONDS` | 300 seconds |
| `HKGAI_MODEL` | `t2_hkgai-v3_fp8_1m_e7` |

The client appends `/chat/completions` to the base URL, sends a Bearer token,
and reads text replies, native tool calls or structured JSON according to the requested operation. The host validates tool names, arguments and field types before executing a member action. Do not include `/chat/completions` in
`HKGAI_BASE_URL`. The course URL copied from the learning platform must not
contain the text `Links to an external site.`.

On 2026-10-29, a single authenticated request to this default endpoint with the
course model returned `OK` (77 prompt tokens, 2 completion tokens). This checks
connectivity and response parsing, not a complete multi-agent evaluation.

Install the HTTP dependency if necessary: `python -m pip install -e ".[real]"`.

## Windows PowerShell

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe harness/run_eval.py --limit 1 --out .eval-work/reports/hkgai-smoke.md
```

The evaluation needs Docker and the sandbox image described in
[docker-runtime.md](docker-runtime.md). It runs agent tasks, so even one task
may make several billable model calls. To check only the model connection:

```powershell
python -c "from agentevo import HKGAILLM, Message; print(HKGAILLM(max_retries=0).complete([Message('user', 'Reply with OK only.')]))"
```

The connection-only command assumes the virtual environment is active and
does not need Docker.

## macOS / Linux (bash)

```bash
.venv/bin/python harness/run_eval.py --limit 1 --out .eval-work/reports/hkgai-smoke.md
```

Use `--model MODEL_ID` to override `HKGAI_MODEL`. Environment settings are read
at process start/client creation, and are not loaded automatically from `.env`.
The key lookup order is: explicit Python argument, environment variable,
then `hkgai.local.json`. This local file contains a JSON object with an
`api_key` string. This checkout tracks that configuration file; environments without it can set the environment variable instead. Missing or malformed keys
produce an error rather than falling back to DeepSeek.

The model client runs on the host.
Agents keep separate client/token-usage objects while using the same configured
provider. The planner and model-based distiller also use the selected backend.
