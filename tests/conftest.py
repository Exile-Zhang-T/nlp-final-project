"""Shared pytest fixtures.

Makes ``src/`` importable without an editable install, and exposes a few
helpers that several test modules need.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture()
def tmp_workspace_root(tmp_path: Path) -> Path:
    root = tmp_path / "workspaces"
    root.mkdir()
    return root


@pytest.fixture(scope="session")
def docker_ready() -> bool:
    from agentevo.sandbox import DockerSandbox

    pool = DockerSandbox()
    return pool.available() and pool.image_present()


@pytest.fixture()
def docker_runtime(docker_ready):
    from agentevo.sandbox import DockerSandbox

    if not docker_ready:
        pytest.skip("Docker Linux engine or agentevo-sandbox image unavailable")
    with DockerSandbox() as pool:
        yield pool
