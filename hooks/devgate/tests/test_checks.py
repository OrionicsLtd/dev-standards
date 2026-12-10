"""Unit tests for running checks: a tool that is not installed is neither a pass nor a failure."""

from pathlib import Path

import pytest

from devgate.checks import Result, run
from devgate.config import Check
from devgate.gate import _summary

SPAWN_ERROR = """#!/bin/sh
echo "error: Failed to spawn: \\`$3\\`" >&2
echo "Caused by: No such file or directory (os error 2)" >&2
exit 2
"""


def _runner(tmp_path: Path, body: str) -> Path:
    script = tmp_path / "fake-uv"
    script.write_text(body)
    script.chmod(0o755)
    return script


def test_missing_binary_is_not_a_pass(tmp_path: Path) -> None:
    result = run(Check("lint", "no-such-tool-xyz {py}"), tmp_path, ("a.py",), 10)
    assert result.missing and not result.passed and not result.skipped
    assert result.output == "no-such-tool-xyz not installed"


def test_runner_that_cannot_spawn_the_tool_is_missing(tmp_path: Path) -> None:
    fake = _runner(tmp_path, SPAWN_ERROR)
    check = Check("pyright", f"{fake} run --quiet pyright", filtered=True)
    result = run(check, tmp_path, ("a.py",), 10)
    assert result.missing and not result.passed
    assert result.output == "pyright not installed"


def test_spawn_failure_for_the_tool_is_found_after_others(tmp_path: Path) -> None:
    body = "#!/bin/sh\necho 'error: Failed to spawn: `other`' >&2\n" + SPAWN_ERROR.split("\n", 1)[1]
    fake = _runner(tmp_path, body)
    result = run(Check("pyright", f"{fake} run --quiet pyright"), tmp_path, ("a.py",), 10)
    assert result.missing and result.output == "pyright not installed"


@pytest.mark.parametrize(
    "body",
    [
        "#!/bin/sh\necho boom >&2\nexit 2\n",
        "#!/bin/sh\necho 'error: Failed to spawn: `other`' >&2\nexit 2\n",
    ],
)
def test_other_runner_errors_are_failures(tmp_path: Path, body: str) -> None:
    fake = _runner(tmp_path, body)
    result = run(Check("pyright", f"{fake} run --quiet pyright"), tmp_path, ("a.py",), 10)
    assert not result.missing and not result.passed


def test_summary_lists_missing_checks() -> None:
    results = [
        Result("ruff", True, 1.0),
        Result("pyright", False, 0.0, "pyright not installed", missing=True),
        Result("mypy", True, 0.0, skipped=True),
    ]
    assert _summary(results, [], []) == "devgate: ruff ✓ · pyright – not installed (1s)"


ECHO_FAIL = "sh -c 'echo \"$@\"; exit 1' sh"


def test_check_skips_without_its_files(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    check = Check("c", f"touch {marker}", suffixes=(".go",))
    result = run(check, tmp_path, ("a.py",), 10)
    assert result.passed and result.skipped and not marker.exists()


def test_check_runs_with_its_files(tmp_path: Path) -> None:
    result = run(Check("c", "false", suffixes=(".go",)), tmp_path, ("a.py", "b.go"), 10)
    assert not result.passed and not result.skipped


def test_check_without_suffixes_always_runs(tmp_path: Path) -> None:
    assert not run(Check("c", "false"), tmp_path, ("README.toml",), 10).passed


@pytest.mark.parametrize(
    ("command", "suffixes", "changed", "output"),
    [
        ("{files}", (".ts",), ("a.py", "b.ts", "c/d.ts"), "b.ts c/d.ts"),
        ("{files}", (), ("a.py", "b.ts"), "a.py b.ts"),
        ("{py} {files}", (".sh",), ("a.py", "x.sh"), "a.py x.sh"),
    ],
)
def test_files_expands_to_matching_changed_files(
    tmp_path: Path, command: str, suffixes: tuple[str, ...], changed: tuple[str, ...], output: str
) -> None:
    result = run(Check("c", f"{ECHO_FAIL} {command}", suffixes=suffixes), tmp_path, changed, 10)
    assert result.output == output


@pytest.mark.parametrize("changed", [("a.py",), ("x.sh",)])
def test_check_skips_when_any_list_is_empty(tmp_path: Path, changed: tuple[str, ...]) -> None:
    check = Check("c", f"{ECHO_FAIL} {{py}} {{files}}", suffixes=(".sh",))
    result = run(check, tmp_path, changed, 10)
    assert result.passed and result.skipped


@pytest.mark.parametrize(
    ("changed", "suffixes", "expected"),
    [
        ((), (".go",), ""),
        (("a.go", "b.py", "c.go"), (".go",), "a.go c.go"),
        (("z.ts", "a.tsx", "m.ts"), (".ts", ".tsx"), "z.ts a.tsx m.ts"),
        (("a.py", "b.py"), (".py",), "a.py b.py"),
        (("x.gox", "y.go"), (".go",), "y.go"),
    ],
)
def test_files_expansion_is_an_ordered_sublist(
    tmp_path: Path, changed: tuple[str, ...], suffixes: tuple[str, ...], expected: str
) -> None:
    result = run(Check("c", f"{ECHO_FAIL} {{files}}", suffixes=suffixes), tmp_path, changed, 10)
    assert result.output == expected
    assert result.skipped == (not expected)


@pytest.mark.parametrize("message", ["sh: eslint: command not found", "sh: 1: eslint: not found"])
def test_exit_127_is_a_missing_tool(tmp_path: Path, message: str) -> None:
    fake = _runner(tmp_path, f"#!/bin/sh\necho '{message}' >&2\nexit 127\n")
    result = run(Check("lint", str(fake)), tmp_path, ("a.ts",), 10)
    assert result.missing and not result.passed
    assert result.output == "eslint not installed"


def test_exit_127_without_message_names_the_command(tmp_path: Path) -> None:
    fake = _runner(tmp_path, "#!/bin/sh\nexit 127\n")
    result = run(Check("lint", f"{fake} run lint"), tmp_path, ("a.ts",), 10)
    assert result.missing and result.output == f"{fake} not installed"


def test_other_exit_codes_still_fail(tmp_path: Path) -> None:
    fake = _runner(tmp_path, "#!/bin/sh\necho 'sh: eslint: command not found' >&2\nexit 3\n")
    result = run(Check("lint", str(fake)), tmp_path, ("a.ts",), 10)
    assert not result.missing and not result.passed


def test_plain_check_runs_with_no_changed_files(tmp_path: Path) -> None:
    assert not run(Check("c", "false"), tmp_path, (), 10).skipped
