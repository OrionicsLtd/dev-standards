"""Read the working tree: the length of changed files and the modules each package holds."""

from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from . import style
from .config import Config
from .diff import FileDiff, git


def lengths(root: Path, paths: Iterable[str]) -> dict[str, int]:
    """Count the lines of each of these files that exist and can be read as text."""
    counts = {}
    for path in paths:
        try:
            counts[path] = len((root / path).read_text().splitlines())
        except (OSError, UnicodeDecodeError):
            continue
    return counts


def _listed(root: Path, where: str) -> list[str]:
    """Tracked and untracked files under `where`. Files git ignores, such as a generated
    `_version.py`, are not part of a package's design and don't count."""
    listed = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", where)
    return [path for path in listed.split("\0") if path and (root / path).is_file()]


def package_counts(root: Path, config: Config) -> dict[str, int]:
    """Count the modules in every package of the repository."""
    return dict(
        Counter(style.package(path) for path in _listed(root, ".") if style.is_module(path, config))
    )


def module_counts(root: Path, files: tuple[FileDiff, ...], config: Config) -> dict[str, int]:
    """Count the modules in every package these new modules belong to."""
    counts = {}
    for name in {style.package(file.path) for file in files}:
        children = [path for path in _listed(root, name or ".") if style.package(path) == name]
        counts[name] = sum(style.is_module(path, config) for path in children)
    return counts
