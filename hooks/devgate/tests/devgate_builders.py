"""Builders shared by devgate's tests; a unique name, since this directory is not a package."""

from pathlib import Path

from devgate.diff import FileDiff


def file_diff(path: str, *lines: str, new: bool = False) -> FileDiff:
    """A change to `path` that adds `lines` from line 1 and removes nothing."""
    return FileDiff(path, tuple(enumerate(lines, start=1)), 0, new)


def executable(path: Path, body: str) -> Path:
    """Write a shell script with this body to `path` and make it runnable."""
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path
