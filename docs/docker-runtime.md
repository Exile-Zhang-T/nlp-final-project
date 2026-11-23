# Docker execution on macOS and Windows

Both hosts use Docker Desktop's Linux engine and the same runtime image:

```text
docker build -t agentevo-sandbox:latest sandbox
python harness/run_groups.py
```

The runtime image contains Python, Git and pytest; no repository source,
credentials or agent data is copied into it. Deployment scripts are unchanged.
Existing `auto` and `guarded` preferences now mean Docker, with no fallback.
`seatbelt` and `subprocess` are rejected by configuration. Their legacy Python
classes remain only for explicitly injected trusted tests.

## Boundary and interface

The host owns the LLM client, Team, Room, HumanChannel, scheduling and memory.
Message tools continue to call those host objects directly; agent communication
does not cross Docker networking and works with container networking disabled.

`Sandbox.run(argv, workspace_root, timeout, env)` returns the existing
`ExecResult`. The Docker pool resolves each workspace to one dedicated container.
Only that directory is mounted read/write as `/workspace`. No sibling workspace,
shared memory, host home, Docker socket or application repository is mounted.
The root filesystem is read-only; `/tmp` is private and limited. Network is off
unless explicitly enabled on the DockerSandbox, with CPU, memory, PID and
capability restrictions applied equally on both hosts.

`repo_root` is an explicit exception for the existing Git tool: that tool runs
in a separate container mounted with only the configured repository. It grants
access to that repository, so do not configure the application's own source
repository as an agent output repository. Git push additionally requires the
existing host policy plus deliberately configured network/authentication; host
credentials are never mounted or forwarded automatically.
Git trusts only the explicitly mounted `/workspace` repository regardless of
host UID mapping. Configure commit author identity in that repository's local
Git configuration; the host's global Git identity is not imported.

Each workspace has a separate host lock. Commands in one workspace are serial;
different agents execute concurrently. Commands use `docker exec`, so successive
steps reuse the container and private `/tmp`. A dead container is recreated.
Containers are owned by one pool instance and are not shared across scenarios
or host processes. Files persist through the workspace mount; idle/background
processes can persist until a timeout or explicit close.

The timeout bounds each execution call, excluding initial container creation.
When it expires, the host client is terminated using the host OS mechanism and
the entire container is forcibly removed, stopping its descendants. Cleanup
failure raises an error and prohibits reuse until cleanup succeeds. A later
call creates a fresh container with the existing workspace files.

Use `with build_scenario(...) as scenario:` or `scenario.close()` after the last
run. Close waits for in-flight calls and removes only containers owned by that
instance. Demo and evaluation runners close in `finally`; ordinary interpreter
exit also attempts cleanup. A forced host crash can leave containers labelled
`agentevo.sandbox=true`; cleanup after such a crash is an operator action. Close
the old scenario before resetting its directory.

## Paths and persistence

The Docker client retains the host's Docker Desktop context configuration.
Those host environment variables are not passed into the container. Python
tools use `/usr/local/bin/python` inside the image and workspace-relative POSIX
paths, independent of Windows Python aliases or macOS interpreter locations.

Team, memory and journal files remain on the host. All writers use stable
sidecar locks: `msvcrt` byte locks on Windows and `flock` on macOS/Linux, plus
per-path thread locks. Store locks cover the complete read-modify-write, with
separate nested append locks. All processes must use this locking interface;
these advisory locks do not coordinate arbitrary external editors or network
filesystems with incompatible locking semantics.

## Verification (2026-10-23)

Windows / Python 3.11:

- Targeted regression suite (memory, team, journal, tools, parallel scheduling,
  configuration, task board, input distribution, agent tools and sandbox):
  **281 passed, 10 skipped** before the runtime image was available.
- After building the image, `pytest tests/test_docker_runtime.py
  tests/test_sandbox.py tests/test_agent_tools.py`: **61 passed, 2 skipped**.
  This includes real Docker execution, private mounts, container reuse, Git
  commits, disabled network, timeout cleanup, and the agent execution loop.
  The two skips are the legacy macOS Seatbelt integration tests.
- No containers with the test pool's `agentevo.sandbox=true` label remained.

Linux / Python 3.12 in a temporary test container: **4 passed** for competing
task claims, unique message/task IDs, unique memory IDs and whole-process-group
timeout cleanup. Source and tests were mounted read-only; the Hypothesis test
dependency was installed temporarily in that test container, not the runtime
image. These checks exercise the POSIX branch; macOS itself was not available
for a native run. The counts above overlap and are not a full-suite result.
