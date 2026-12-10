"""Run the repository's configured checks and keep only the output worth reading."""

import re
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

MAX_OUTPUT_LINES = 25
# How `uv run` reports a tool absent from the environment: it exits non-zero rather than
# raising FileNotFoundError, and the message names no changed file, so filtering would pass it.
SPAWN_FAILED = re.compile(r"^error: Failed to spawn: `([^`]+)`", re.MULTILINE)
# What `sh` returns, and so npm, pnpm and yarn scripts, when a command isn't installed.
COMMAND_NOT_FOUND = 127
# bash says `sh: eslint: command not found`, dash `sh: 1: eslint: not found`.
NOT_FOUND = re.compile(r"(\S+): (?:command )?not found")
PYTHON = (".py", ".pyi")


@dataclass(frozen=True)
class Check:
    """One command to run. `{py}` expands to the changed Python files and `{files}` to the changed
    files ending in one of `suffixes` (every changed file when it is empty); a check whose
    `suffixes` or placeholders match no changed file is skipped. `filtered` keeps only failure
    lines that name a changed file, so problems already present elsewhere don't block."""

    name: str
    cmd: str
    filtered: bool = False
    suffixes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Result:
    """Outcome of one check: `output` holds the failure lines, empty when it passed. A `missing`
    check could not run because its tool is not installed: neither passed nor failed."""

    name: str
    passed: bool
    seconds: float
    output: str = ""
    skipped: bool = False
    missing: bool = False


def _missing(check: Check, tool: str, seconds: float) -> Result:
    return Result(check.name, False, seconds, f"{tool} not installed", missing=True)


def _relevant(output: str, changed: tuple[str, ...]) -> str:
    """Keep the lines that mention a changed file."""
    return "\n".join(line for line in output.splitlines() if any(p in line for p in changed))


def _tail(output: str) -> str:
    lines = output.strip().splitlines()
    if len(lines) <= MAX_OUTPUT_LINES:
        return "\n".join(lines)
    return "\n".join(
        [f"... {len(lines) - MAX_OUTPUT_LINES} earlier lines", *lines[-MAX_OUTPUT_LINES:]]
    )


def _argv(check: Check, changed: tuple[str, ...]) -> list[str] | None:
    """The command with its placeholders filled in, or None when it has no changed file to see."""
    matching = tuple(path for path in changed if path.endswith(check.suffixes or ("",)))
    lists = {"{py}": tuple(path for path in changed if path.endswith(PYTHON)), "{files}": matching}
    words = shlex.split(check.cmd)
    if (check.suffixes and not matching) or any(
        word in lists and not lists[word] for word in words
    ):
        return None
    return [arg for word in words for arg in lists.get(word, (word,))]


def run(check: Check, root: Path, changed: tuple[str, ...], timeout: int) -> Result:
    """Run one check against the changed files."""
    argv = _argv(check, changed)
    if argv is None:
        return Result(check.name, True, 0.0, skipped=True)
    started = time.monotonic()
    try:
        done = subprocess.run(argv, cwd=root, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return Result(check.name, False, timeout, f"timed out after {timeout}s")
    except FileNotFoundError as error:
        return _missing(check, error.filename or argv[0], 0.0)
    seconds = time.monotonic() - started
    if done.returncode == 0:
        return Result(check.name, True, seconds)
    output = done.stdout + done.stderr
    if done.returncode == COMMAND_NOT_FOUND:
        absent = NOT_FOUND.search(output)
        return _missing(check, absent.group(1) if absent else argv[0], seconds)
    unspawned = [tool for tool in SPAWN_FAILED.findall(output) if tool in argv]
    if unspawned:
        return _missing(check, unspawned[0], seconds)
    if check.filtered:
        output = _relevant(output, changed)
        if not output:
            return Result(check.name, True, seconds)
    return Result(check.name, False, seconds, _tail(output))


def run_all(
    checks: tuple[Check, ...], root: Path, changed: tuple[str, ...], timeout: int
) -> list[Result]:
    """Run every check in order; later checks still run after an earlier one fails."""
    return [run(check, root, changed, timeout) for check in checks]
