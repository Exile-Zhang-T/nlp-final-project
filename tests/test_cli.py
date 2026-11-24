"""Command-line defaults for the persistent workbench."""

from harness.run_groups import make_skill_sync, parse_args


def test_workbench_skill_sync_is_opt_in(monkeypatch) -> None:
    assert make_skill_sync(parse_args(["--demo"])) is None
    assert make_skill_sync(parse_args(["--no-skill-sync"])) is None

    seen = {}

    class Manager:
        def __init__(self, *args, **kwargs):
            seen["args"] = args
            seen["kwargs"] = kwargs

        def sync(self, *, force):
            seen["force"] = force

    monkeypatch.setattr("harness.run_groups.SkillSyncManager", Manager)
    manager = make_skill_sync(parse_args(["--skills"]))
    assert isinstance(manager, Manager)
    assert seen["kwargs"]["remote"] == "origin"
    assert seen["kwargs"]["branch"] == "main"
    assert seen["force"] is True

