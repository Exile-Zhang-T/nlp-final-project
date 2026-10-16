"""The deploy artifacts are artifacts someone will actually run.

A unit file is code that has never been compiled and is usually tested by
editing it in place on the machine that needs it. Two failure modes are worth
catching here rather than during a demo:

* **It is not well-formed.** An XML comment may not contain a double hyphen,
  and `plutil -lint` accepts such a file while a real XML parser rejects it --
  so "it worked for me" depends on which tool looked at it.
* **A placeholder survived.** `__USER__` and `__CHECKOUT__` are meant to be
  replaced; a unit installed with one still in it fails at the first run, in
  the one place nobody is watching.
"""

from __future__ import annotations

import plistlib
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


def test_the_launchd_unit_is_well_formed_plist() -> None:
    payload = plistlib.loads((DEPLOY / "com.agentevo.health.plist").read_bytes())
    assert payload["Label"] == "com.agentevo.health"
    assert payload["ProgramArguments"][-1] == "agentevo.health"
    assert isinstance(payload["StartInterval"], int) and payload["StartInterval"] > 0
    # Both streams into one file, or a failure that only writes to stderr is
    # invisible in the log an operator is told to read.
    assert payload["StandardOutPath"] == payload["StandardErrorPath"]


def test_the_launchd_unit_runs_the_command_the_readme_names() -> None:
    payload = plistlib.loads((DEPLOY / "com.agentevo.health.plist").read_bytes())
    joined = " ".join(payload["ProgramArguments"])
    assert "-m agentevo.health" in joined
    # The checkout has to be on the import path or the module is not findable.
    assert "src" in payload["EnvironmentVariables"]["PYTHONPATH"]


def test_the_systemd_units_agree_with_each_other_and_with_the_plist() -> None:
    service = (DEPLOY / "agentevo-health.service").read_text(encoding="utf-8")
    timer = (DEPLOY / "agentevo-health.timer").read_text(encoding="utf-8")
    assert "ExecStart=" in service and "agentevo.health" in service
    assert "Type=oneshot" in service
    # A timer that does not name its unit relies on a filename coincidence.
    assert "Unit=agentevo-health.service" in timer
    assert "OnUnitActiveSec=" in timer
    assert "[Install]" in service and "[Install]" in timer


@pytest.mark.parametrize(
    "name",
    ["com.agentevo.health.plist", "agentevo-health.service", "agentevo-health.timer"],
)
def test_every_unit_says_what_to_replace(name: str) -> None:
    """The placeholders are documented where they appear, not only in a README."""
    text = (DEPLOY / name).read_text(encoding="utf-8")
    placeholders = {token for token in ("__USER__", "__CHECKOUT__") if token in text}
    assert placeholders, f"{name} uses no placeholder, so it is not a template"
    # The checkout has to be named in every one of them: it is how the unit
    # finds both the code and the documentation.
    assert "__CHECKOUT__" in placeholders
    # ...and the substitution is explained near the top rather than only used.
    head = "\n".join(text.splitlines()[:14])
    assert "Replace" in head or "replace" in head


def test_the_deploy_readme_names_the_commands_and_the_silences() -> None:
    doc = (DEPLOY / "README.md").read_text(encoding="utf-8")
    for command in ("agentevo.health", "agentevo.doctor"):
        assert command in doc
    # The exit codes are the contract a supervisor depends on.
    assert "`0`" in doc and "`2`" in doc and "`3`" in doc
    # And what is deliberately absent, so its absence is a decision rather than
    # an oversight.
    for absent in ("container image", "metrics server", "log rotation", "alerting thresholds"):
        assert absent in doc
