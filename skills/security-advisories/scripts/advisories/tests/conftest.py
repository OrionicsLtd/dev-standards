"""Fakes for the local tools the suite can't assume are installed."""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

RUNTIMES = ("node", "python3", "go")


@pytest.fixture
def fake_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str, str], None]:
    """Install shell scripts as tools first on PATH; the runtimes start out printing no version."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    def install(name: str, body: str) -> None:
        tool = bin_dir / name
        tool.write_text(f"#!/bin/sh\n{body}\n")
        tool.chmod(0o755)

    for runtime in RUNTIMES:
        install(runtime, "exit 1")
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    return install
