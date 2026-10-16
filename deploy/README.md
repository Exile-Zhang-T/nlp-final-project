# Running this outside a terminal

Everything in this repository runs as a library, a command, or a browser-plugin
backend. This directory is the part that turns "it works when I type it" into
"it is running": a health check a supervisor can call, and unit files for the
two init systems that matter for a macOS development machine and a Linux host.

Nothing here is required to use the project. It is required to *operate* it --
to notice that a store stopped being healthy, or that a run is taking minutes
instead of seconds, without someone remembering to look.

---

## The three commands worth wiring up

| Command | Answers | Exit codes |
|---|---|---|
| `python -m agentevo.health` | is the store usable right now | `0` healthy, `2` damaged, `3` bad configuration |
| `python -m agentevo.doctor` | what exactly is wrong, and can it be repaired | `0` clean, `2` needs attention, `3` bad configuration |
| `python -m agentevo.health --prometheus` | the numbers, in a scrapeable form | `0` |

**Run them from the checkout with the package on the path.** The sources live
under `src/`, so a bare `python -m agentevo.health` fails with
`No module named 'agentevo'` unless you have installed it:

```bash
cd <checkout> && PYTHONPATH=src python -m agentevo.health --root ~/.agentevo
pip install -e .            # ...or install it once and drop the prefix
```

The unit files below set `PYTHONPATH` for you, which is why they do not need
the install.

An exit code of `2` versus `3` is deliberate: "the data is damaged" and "the
settings cannot be read" have different owners, and collapsing them into one
code makes a supervisor page the wrong person.

---

## Configuration

Every setting is read once, in `agentevo.config`, and can be printed:

```bash
python -c "from agentevo import Settings; print(Settings.from_env().describe())"
```

| Variable | Default | Meaning |
|---|---|---|
| `AGENTEVO_ROOT` | `~/.agentevo` | where the memory and team stores live |
| `AGENTEVO_SANDBOX` | `guarded` | `guarded` \| `seatbelt` \| `docker` \| `subprocess` \| `auto` |
| `AGENTEVO_LOG_LEVEL` | `warning` | `debug` \| `info` \| `warning` \| `error` |
| `AGENTEVO_LOG_FILE` | standard error | where structured logs go |
| `AGENTEVO_MAX_PARALLEL` | `4` | widest scheduler the orchestrator may use |
| `AGENTEVO_LIVE_SEARCH` | `0` | allow the network-backed search test |
| `AGENTEVO_DEBUG` | `0` | verbose recall diagnostics in the browser plugin |
| `AGENTEVO_PYTHON` | discovered | interpreter the plugin should launch |
| `AGENTEVO_ROOT_CHECKOUT` | this checkout | repository the plugin should run from |
| `DEEPSEEK_API_KEY` | unset | only needed for the real-model backend |

A yes/no variable must actually be yes or no. `AGENTEVO_LIVE_SEARCH=tes` is an
error rather than a silent "off", because a silent "off" is how a real network
check went unrun for several rounds while the tests around it stayed green.

`Settings.describe()` reports whether the API key is set, never its value: a
diagnostics command is exactly the thing that ends up pasted into a chat.

---

## macOS: launchd

`com.agentevo.health.plist` runs the health check every fifteen minutes and
appends the result to a log. It is an `LaunchOnlyOnce`-style agent rather than a
daemon: the check is a short-lived process, and keeping a resident process
alive would reintroduce exactly the lifecycle problem this project deliberately
avoids.

```bash
# Replace __USER__ and __CHECKOUT__ first, then:
cp deploy/com.agentevo.health.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.agentevo.health.plist
launchctl list | grep agentevo          # a non-zero exit code shows up here
tail -f ~/Library/Logs/agentevo-health.log
```

To stop it: `launchctl unload ~/Library/LaunchAgents/com.agentevo.health.plist`.

---

## Linux: systemd

`agentevo-health.service` plus `agentevo-health.timer`. A timer rather than a
cron entry so the schedule and the failure show up in one place, and so
`systemctl status agentevo-health` is a complete answer.

```bash
sudo cp deploy/agentevo-health.service deploy/agentevo-health.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now agentevo-health.timer
systemctl list-timers agentevo-health.timer
journalctl -u agentevo-health.service -n 50
```

Both unit files assume a conda environment at `__CONDA_ENV__`; edit the paths
for your install.

---

## What is deliberately *not* here

* **No container image.** The Docker backend in the sandbox is about isolating
  *tool calls*, not about shipping this system; a container image would need a
  decision about which model credentials it is allowed to see, and that decision
  belongs to whoever deploys it.
* **No metrics server.** `--prometheus` writes the exposition format to standard
  output. Attaching an HTTP listener means owning a port, a bind address and a
  TLS story -- three things that are trivial to get wrong and easy to add once
  something actually needs to scrape it.
* **No log rotation.** `AGENTEVO_LOG_FILE` appends forever. Log rotation is the
  kind of thing that should be done by the tool that already does it
  (`newsyslog`, `logrotate`) rather than reimplemented here.
* **No alerting thresholds.** Nothing in this repository knows what a healthy
  completion rate looks like for your task set. Guessing one would produce
  alerts nobody trusts.
