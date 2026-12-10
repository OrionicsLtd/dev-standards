"""Checks found from the tooling a repository already has at its root, one group per ecosystem."""

import json
import shlex
import shutil
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .checks import PYTHON, Check

JS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
GO = (".go",)
RUST = (".rs",)
SOLIDITY = (".sol",)
SHELL = (".sh",)
# The more specific manager wins when a repo holds lock files for several.
LOCK_FILES = (
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("bun.lock", "bun"),
    ("bun.lockb", "bun"),
)
# (check, script names in order of preference, filtered)
SCRIPTS = (
    ("format", ("format:check", "fmt:check"), True),
    ("lint", ("lint",), True),
    ("typecheck", ("typecheck", "type-check"), True),
    ("test", ("test",), False),
)
# What `npm init` writes as the test script; running it would fail every turn.
NPM_PLACEHOLDER = "no test specified"
# Seconds to wait for the project's interpreter to answer whether it has a module.
PROBE_TIMEOUT = 30
GOLANGCI_CONFIGS = (".golangci.yml", ".golangci.yaml", ".golangci.toml", ".golangci.json")


def _runner(root: Path) -> str:
    """Return the command prefix that runs tools inside the project's environment."""
    if (root / "uv.lock").exists():
        return "uv run --quiet "
    if (root / "poetry.lock").exists():
        return "poetry run "
    if (root / ".venv/bin").is_dir():
        return str(root / ".venv/bin") + "/"
    return ""


def _has(root: Path, tool: dict[str, Any], key: str, *files: str) -> bool:
    return key in tool or any((root / name).exists() for name in files)


def _imports(run: str, root: Path, module: str) -> bool:
    """Whether the project's own environment, reached through `run`, can import `module`. Without
    a runner the pytest on PATH may sit in any interpreter, so the answer is no."""
    if not run:
        return False
    try:
        probe = subprocess.run(
            [*shlex.split(f"{run}python"), "-c", f"import {module}"],
            cwd=root,
            capture_output=True,
            timeout=PROBE_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def _python(root: Path) -> list[Check]:
    pyproject = root / "pyproject.toml"
    tool = tomllib.loads(pyproject.read_text()).get("tool", {}) if pyproject.exists() else {}
    run = _runner(root)
    checks: list[Check] = []
    if _has(root, tool, "ruff", "ruff.toml", ".ruff.toml"):
        checks += [
            Check("ruff", f"{run}ruff check --quiet {{py}}", suffixes=PYTHON),
            Check("ruff-format", f"{run}ruff format --check --quiet {{py}}", suffixes=PYTHON),
        ]
    if _has(root, tool, "pyright", "pyrightconfig.json"):
        checks.append(Check("pyright", f"{run}pyright", filtered=True, suffixes=PYTHON))
    if _has(root, tool, "mypy", "mypy.ini", ".mypy.ini"):
        checks.append(Check("mypy", f"{run}mypy {{py}}", filtered=True, suffixes=PYTHON))
    python_project = pyproject.exists() or (root / "setup.py").exists()
    has_pytest = _has(root, tool, "pytest", "pytest.ini", "conftest.py", "tests")
    if python_project and has_pytest and (run or shutil.which("pytest")):
        parallel = " -n auto" if _imports(run, root, "xdist") else ""
        command = f"{run}pytest -q -x --no-header -p no:cacheprovider{parallel}"
        checks.append(Check("pytest", command, suffixes=PYTHON))
    return checks


def _scripts(path: Path) -> dict[str, str]:
    """The `scripts` table of a `package.json`, or nothing when it can't be read as one."""
    try:
        scripts = json.loads(path.read_text()).get("scripts", {})
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(scripts, dict) or not all(isinstance(v, str) for v in scripts.values()):
        return {}
    return scripts


def _js(root: Path) -> list[Check]:
    scripts = _scripts(root / "package.json")
    manager = next((pm for lock, pm in LOCK_FILES if (root / lock).exists()), "npm")
    checks = []
    for name, candidates, filtered in SCRIPTS:
        script = next((script for script in candidates if script in scripts), None)
        if script is None or (name == "test" and NPM_PLACEHOLDER in scripts[script]):
            continue
        checks.append(Check(name, f"{manager} run {script}", filtered, JS))
    return checks


def _go(root: Path) -> list[Check]:
    if not (root / "go.mod").exists():
        return []
    checks = [
        Check("gofmt", "gofmt -d {files}", False, GO),
        Check("go-vet", "go vet ./...", True, GO),
    ]
    configured = any((root / name).exists() for name in GOLANGCI_CONFIGS)
    if configured and shutil.which("golangci-lint"):
        checks.append(Check("golangci-lint", "golangci-lint run", True, GO))
    return [*checks, Check("go-test", "go test ./...", False, GO)]


def _rust(root: Path) -> list[Check]:
    if not (root / "Cargo.toml").exists():
        return []
    return [
        Check("cargo-fmt", "cargo fmt --check", True, RUST),
        Check("clippy", "cargo clippy --quiet -- -D warnings", True, RUST),
        Check("cargo-test", "cargo test --quiet", False, RUST),
    ]


def _solidity(root: Path) -> list[Check]:
    if not (root / "foundry.toml").exists():
        return []
    return [
        Check("forge-fmt", "forge fmt --check {files}", False, SOLIDITY),
        Check("forge-test", "forge test", False, SOLIDITY),
    ]


def _shell(_root: Path) -> list[Check]:
    if not shutil.which("shellcheck"):
        return []
    return [Check("shellcheck", "shellcheck {files}", False, SHELL)]


ECOSYSTEMS: tuple[Callable[[Path], list[Check]], ...] = (
    _python,
    _js,
    _go,
    _rust,
    _solidity,
    _shell,
)


def detect(root: Path) -> tuple[Check, ...]:
    """Derive checks from the tools the repository already configures, in ecosystem order."""
    return tuple(check for ecosystem in ECOSYSTEMS for check in ecosystem(root))
