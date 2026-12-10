"""Fixtures shared by devgate's tests."""

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temp HOME, so the user's own settings never reach a test."""
    path = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(path))
    (path / ".claude").mkdir()
    return path


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A repository holding one committed `app.py`, built once since git setup is slow."""
    path = tmp_path_factory.mktemp("template")
    # The user's global git config (signing, hooks) must not reach the template.
    env = {**os.environ, "HOME": str(tmp_path_factory.mktemp("template-home"))}

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=path, env=env, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (path / "app.py").write_text("x = 1\n")
    git("add", ".")
    git("commit", "-qm", "init")
    return path


@pytest.fixture
def make_repo(repo_template: Path) -> Callable[[Path], Path]:
    """Copy the template repository to a path, so each test gets its own."""

    def make(path: Path) -> Path:
        shutil.copytree(repo_template, path)
        return path

    return make
