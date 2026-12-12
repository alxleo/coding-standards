"""Shared test configuration — adds scripts/ci to import path and isolates git config."""

import os
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "ci"))


@pytest.fixture(autouse=True)
def isolated_git_config(tmp_path: Path) -> Iterator[None]:
    """Keep every test away from the developer's own git configuration.

    Git reads the global file named by GIT_CONFIG_GLOBAL, so a test that runs
    `git config --global` edits a throwaway file, and the system file is
    skipped.  Restoring the environment afterwards also removes the
    GIT_CONFIG_COUNT settings that entrypoint code exports.
    """
    with patch.dict(os.environ):
        for name in [name for name in os.environ if name.startswith("GIT_CONFIG_")]:
            del os.environ[name]
        os.environ["GIT_CONFIG_GLOBAL"] = str(tmp_path / "global.gitconfig")
        os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
        yield
