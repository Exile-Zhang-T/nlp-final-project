"""The browser plugin's contract with an experimental host.

DeepSeek Harness is at ``0.2.0-rc.2``. A release candidate can move any surface
it likes, and the way this plugin finds out is the worst possible one: dsh
prints ``1 entry did not activate``, or says nothing at all, and the only
symptom is that a prompt section is quietly missing.

So the plugin declares the host surfaces it uses (``HOST_API``), probes them
before touching them, and degrades with a sentence naming what is missing. The
tests here hold that up from three directions:

* **Execute it.** ``integrations/dsh-plugin/test/activate.mjs`` builds a
  stand-in host, calls ``apply``, and reports what came out -- including the
  degraded paths. There is no Python-side substitute for running the
  JavaScript that actually ships.
* **No undeclared reach-ins.** The source is scanned for ``ctx.<something>``
  and every one of them must appear in ``HOST_API``. A plugin that reaches for
  one extra surface works until the build that removes it.
* **Version drift is a failing test.** The version the plugin was verified
  against is written down, and if a dsh binary is present its version must
  match. An upgrade that changes the host is then a red test rather than a
  mystery.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "integrations" / "dsh-plugin"
INDEX = PLUGIN / "lib" / "index.js"
BRIDGE = PLUGIN / "lib" / "bridge.js"
ACTIVATE = PLUGIN / "test" / "activate.mjs"

DSH_CANDIDATES = (
    Path("/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh"),
)


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; the plugin is JavaScript and cannot be tested without it")
    return node


def _declared_host_api() -> list[str]:
    match = re.search(r"export const HOST_API = \[(.*?)\n\];", INDEX.read_text(), re.S)
    assert match, "HOST_API must be a literal array in lib/index.js"
    return re.findall(r'\[\s*"([^"]+)"', match.group(1))


def _code_only(text: str) -> str:
    """Strip comments, so a doc comment is not mistaken for a reach-in.

    The plugin's own header explains the rule by quoting `ctx.something` as a
    hypothetical. A scanner that cannot tell code from prose would fail on the
    explanation rather than on the code -- and, worse, would miss a real
    reach-in written inside a comment-shaped line.
    """
    without_blocks = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)(?<![:'\"])//.*$", "", without_blocks)


# ---------------------------------------------------------------------------
# it runs
# ---------------------------------------------------------------------------
def test_the_plugin_activates_against_a_stand_in_host() -> None:
    result = subprocess.run(
        [_node(), str(ACTIVATE), "--json"],
        capture_output=True,
        text=True,
        cwd=PLUGIN,
        check=False,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["failures"] == 0, [
        entry for entry in report["results"] if not entry["ok"]
    ]
    assert len(report["results"]) >= 15


def test_both_javascript_files_parse() -> None:
    """A syntax error is exactly the "did not activate" failure of the header."""
    node = _node()
    for path in (INDEX, BRIDGE):
        result = subprocess.run(
            [node, "--check", str(path)], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, f"{path.name}: {result.stderr}"


def test_the_plugin_imports_nothing_from_the_host() -> None:
    """The fix that made it load at all.

    A plugin installed by path resolves its imports from its own directory, and
    the host's packages are not there -- which produced "failed to import" with
    no explanation. Depending on the registry copies instead is a version
    mismatch rather than a fix, so the answer is to depend on nothing.
    """
    for path in (INDEX, BRIDGE):
        text = path.read_text()
        imports = re.findall(r'from\s+"([^"]+)"', text)
        assert all(
            not name.startswith("@deepseek-ai/") for name in imports
        ), f"{path.name} imports the host: {imports}"
        assert all(
            name.startswith(".") or name.startswith("node:")
            for name in imports
        ), f"{path.name} depends on something outside itself: {imports}"


# ---------------------------------------------------------------------------
# it only touches what it declared
# ---------------------------------------------------------------------------
def test_every_host_surface_it_touches_is_declared() -> None:
    """Drift guard for the declared contract.

    The plugin probes ``HOST_API`` before using it. A reach-in that is not on
    that list would not be probed, so a host that moved it would produce a
    failure with no diagnostic -- the silent case this whole file exists for.
    """
    declared = _declared_host_api()
    assert declared, "HOST_API is empty, so the probe checks nothing"

    used = set(re.findall(r"\bctx\.([A-Za-z_][A-Za-z0-9_.]*)", _code_only(INDEX.read_text())))
    assert used >= {"on", "tools.register", "systemPrompt.variable"}, (
        f"the scan found too little ({sorted(used)}); the pattern is wrong, not the plugin"
    )
    for path in used:
        assert any(
            path == candidate or path.startswith(candidate + ".")
            for candidate in declared
        ), f"ctx.{path} is used but not declared in HOST_API"


def test_the_declared_contract_is_the_one_that_is_probed() -> None:
    """``probeHost`` must not be able to disagree with ``HOST_API``."""
    text = INDEX.read_text()
    assert "export function probeHost(ctx)" in text
    assert "for (const [path, label] of HOST_API)" in text


def test_a_degraded_plugin_says_so_without_being_asked() -> None:
    """A warning gated behind a debug flag is not a warning.

    The symptom of a moved host API is "the experience section is missing",
    which nobody would connect to an upgrade. So the message is unconditional
    and names the missing surface and the fallback.
    """
    text = INDEX.read_text()
    assert "console.warn(" in text
    assert "AGENTEVO_DEBUG" in text  # the debug output elsewhere still exists
    # The warning call itself, which is what has to be unconditional.
    start = text.index("console.warn(")
    call = text[start : text.index(");", start) + 2]
    assert "AGENTEVO_DEBUG" not in call
    assert "MCP" in call
    assert "missing" in call


# ---------------------------------------------------------------------------
# version drift is visible
# ---------------------------------------------------------------------------
def test_the_verified_host_version_is_recorded() -> None:
    match = re.search(r'export const VERIFIED_DSH = "([^"]+)"', INDEX.read_text())
    assert match, "VERIFIED_DSH must be a literal string in lib/index.js"
    assert re.match(r"^\d+\.\d+\.\d+", match.group(1))


def test_the_package_declares_the_host_as_a_peer() -> None:
    manifest = json.loads((PLUGIN / "package.json").read_text())
    assert "@deepseek-ai/cordis" in manifest.get("peerDependencies", {})
    assert manifest["dsh"]["bundle"]["patch"] == "./cordis.patch.yml"
    # The bundle layer has to be listed in `files`, or an install by path
    # copies the JavaScript and leaves the patch behind.
    assert "cordis.patch.yml" in manifest["files"]


def _dsh_binary() -> Path | None:
    override = os.environ.get("DSH_BIN", "").strip()
    if override:
        return Path(override)
    for candidate in DSH_CANDIDATES:
        if candidate.exists():
            return candidate
    return shutil.which("dsh") and Path(shutil.which("dsh"))


def test_the_installed_host_matches_the_verified_one() -> None:
    """The check that turns an upgrade into a red test.

    Skipped when dsh is not installed, because the plugin is useful without a
    local copy of the host and a skip is honest about what was not verified.
    """
    binary = _dsh_binary()
    if binary is None:
        pytest.skip("no dsh binary found; set DSH_BIN to check it")
    result = subprocess.run(
        [str(binary), "--version"], capture_output=True, text=True, check=False, timeout=120
    )
    if result.returncode != 0 or not result.stdout.strip():
        pytest.skip(f"dsh --version did not answer: {result.stderr.strip()[:200]}")
    installed = result.stdout.strip().splitlines()[0].strip()
    verified = re.search(
        r'export const VERIFIED_DSH = "([^"]+)"', INDEX.read_text()
    ).group(1)
    assert installed == verified, (
        f"dsh is {installed} but the plugin was only verified against {verified}. "
        "The plugin probes its host surfaces at activation, so it should degrade "
        "rather than break -- but re-run "
        "`node integrations/dsh-plugin/test/activate.mjs` and update VERIFIED_DSH "
        "once it has been checked."
    )


def test_the_python_side_of_the_plugin_is_reachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bridge shells out to a module that has to exist.

    ``activate.mjs`` exercises this with a good interpreter; this asserts the
    contract directly, so a rename on the Python side fails here rather than as
    an empty tool result in a session.

    ``AGENTEVO_ROOT`` is redirected: without that this test reads -- and, via
    the shared store it creates, *writes* -- the developer's real store under
    the home directory. A test suite that mutates the thing it is testing
    leaves a mark that is invisible until someone goes looking for where those
    files came from.
    """
    import importlib

    monkeypatch.setenv("AGENTEVO_ROOT", str(tmp_path / "store"))
    module = importlib.import_module("agentevo.bridge")
    assert hasattr(module, "handle")
    assert "recall" in module.OPERATIONS
    stats = module.handle({"op": "stats"})
    assert stats["root"] == str(tmp_path / "store"), (
        "the bridge ignored AGENTEVO_ROOT, so this test touched the real store"
    )
    assert "unknown op" in module.handle({"op": "nonsense"})["error"]
