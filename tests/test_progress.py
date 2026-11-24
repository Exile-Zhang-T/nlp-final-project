"""No-progress detection for repeated low-information tool work."""

from agentevo.progress import NoProgressController


def test_empty_searches_nudge_then_stop() -> None:
    guard = NoProgressController()
    decisions = [
        guard.observe(
            "web_search",
            {"query": f"query {index}"},
            ok=True,
            output=f"no results for 'query {index}'",
            artifact_changed=False,
        )
        for index in range(8)
    ]
    assert decisions == [
        "continue",
        "continue",
        "continue",
        "nudge",
        "continue",
        "continue",
        "continue",
        "stop",
    ]


def test_artifact_progress_resets_the_no_progress_streak() -> None:
    guard = NoProgressController()
    for index in range(3):
        assert guard.observe(
            "run_command",
            {"argv": ["python3", "-c", f"print({index})"]},
            ok=True,
            output="1\n",
            artifact_changed=False,
        ) == "continue"
    assert guard.observe(
        "write_file",
        {"path": "report.md", "content": "done"},
        ok=True,
        output="wrote report.md",
        artifact_changed=True,
    ) == "continue"
    assert guard.observe(
        "run_command",
        {"argv": ["python3", "-c", "print('again')"]},
        ok=True,
        output="1\n",
        artifact_changed=False,
    ) == "continue"


def test_real_test_output_counts_as_progress() -> None:
    guard = NoProgressController()
    for index in range(6):
        assert guard.observe(
            "run_command",
            {"argv": ["python3", "-m", "unittest", f"--case={index}"]},
            ok=True,
            output="Ran 45 tests in 1.2s\nOK",
            artifact_changed=False,
        ) == "continue"


def test_reading_distinct_files_counts_as_progress() -> None:
    guard = NoProgressController()
    for index in range(10):
        assert guard.observe(
            "read_file",
            {"path": f"{index}.txt"},
            ok=True,
            output=f"evidence {index}",
            artifact_changed=False,
        ) == "continue"


def test_failed_calls_are_non_progressing() -> None:
    guard = NoProgressController()
    assert guard.observe(
        "read_file",
        {"path": "missing.txt"},
        ok=False,
        output="",
        artifact_changed=False,
    ) == "continue"
    assert guard.streak == 1

