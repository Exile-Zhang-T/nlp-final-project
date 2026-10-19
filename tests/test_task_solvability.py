"""Guard against tasks that ask for information the workspace does not contain."""

from __future__ import annotations

from agentevo.tasks import tasks_for_family


def test_data_extraction_tasks_seed_the_source_they_ask_about() -> None:
    tasks = tasks_for_family("data_extraction")
    assert len(tasks) >= 4

    for task in tasks:
        seeds = dict(task.seed_files)
        assert "source.md" in seeds, (
            f"{task.task_id} asks for {task.must_contain} but seeds no source; "
            "a real model correctly stops and asks where the source is"
        )
        assert "source.md" in task.description

        source = seeds["source.md"].lower()
        for key in task.must_contain:
            assert key.lower() in source, (
                f"{task.task_id} requires {key!r}, but source.md does not "
                "contain that key"
            )
