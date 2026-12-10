"""Unit tests for which checks devgate finds from the files at a repository's root."""

import json
import subprocess
from pathlib import Path

import pytest
from devgate_builders import executable

from devgate.checks import Check
from devgate.detect import detect

PYTHON = (".py", ".pyi")
JS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")


@pytest.fixture(autouse=True)
def bin_dir(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty PATH, so tools installed on this machine never change what is detected."""
    path = tmp_path_factory.mktemp("bin")
    monkeypatch.setenv("PATH", str(path))
    return path


def _install(bin_dir: Path, *tools: str) -> None:
    for tool in tools:
        executable(bin_dir / tool, "exit 0")


def _package(root: Path, **scripts: str) -> None:
    (root / "package.json").write_text(json.dumps({"name": "x", "scripts": scripts}))


def _names(root: Path) -> list[str]:
    return [check.name for check in detect(root)]


def test_python_checks_carry_python_suffixes(tmp_path: Path, bin_dir: Path) -> None:
    _install(bin_dir, "pytest")
    (tmp_path / "pyproject.toml").write_text(
        "[tool.ruff]\n[tool.pyright]\n[tool.mypy]\n[tool.pytest.ini_options]\n"
    )
    (tmp_path / "tests").mkdir()
    found = detect(tmp_path)
    assert [check.name for check in found] == ["ruff", "ruff-format", "pyright", "mypy", "pytest"]
    assert {check.suffixes for check in found} == {PYTHON}


def test_js_scripts_become_checks(tmp_path: Path) -> None:
    _package(
        tmp_path,
        lint="eslint .",
        test="vitest",
        build="tsc",
        **{
            "type-check": "tsc --noEmit",
            "fmt:check": "prettier --check .",
        },
    )
    assert detect(tmp_path) == (
        Check("format", "npm run fmt:check", True, JS),
        Check("lint", "npm run lint", True, JS),
        Check("typecheck", "npm run type-check", True, JS),
        Check("test", "npm run test", False, JS),
    )


def test_first_script_name_wins(tmp_path: Path) -> None:
    _package(tmp_path, typecheck="tsc", **{"type-check": "tsc -b"})
    assert detect(tmp_path) == (Check("typecheck", "npm run typecheck", True, JS),)


@pytest.mark.parametrize(
    ("locks", "manager"),
    [
        (["pnpm-lock.yaml"], "pnpm"),
        (["yarn.lock"], "yarn"),
        (["bun.lock"], "bun"),
        (["bun.lockb"], "bun"),
        ([], "npm"),
        (["package-lock.json"], "npm"),
        (["yarn.lock", "pnpm-lock.yaml"], "pnpm"),
    ],
)
def test_package_manager_follows_the_lock_file(
    tmp_path: Path, locks: list[str], manager: str
) -> None:
    _package(tmp_path, lint="eslint .")
    for lock in locks:
        (tmp_path / lock).write_text("")
    assert [check.cmd for check in detect(tmp_path)] == [f"{manager} run lint"]


def test_npm_placeholder_test_is_ignored(tmp_path: Path) -> None:
    _package(tmp_path, test='echo "Error: no test specified" && exit 1')
    assert detect(tmp_path) == ()


@pytest.mark.parametrize("text", ["{", "[]", '{"scripts": ["lint"]}', '{"scripts": {"lint": 1}}'])
def test_unreadable_package_json_adds_nothing(tmp_path: Path, text: str) -> None:
    (tmp_path / "package.json").write_text(text)
    (tmp_path / "go.mod").write_text("module x\n")
    assert _names(tmp_path) == ["gofmt", "go-vet", "go-test"]


def test_no_scripts_no_js_checks(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"name": "x"}')
    assert detect(tmp_path) == ()


def test_go_module_checks(tmp_path: Path) -> None:
    (tmp_path / "go.mod").write_text("module x\n")
    go = (".go",)
    assert detect(tmp_path) == (
        Check("gofmt", "gofmt -d {files}", False, go),
        Check("go-vet", "go vet ./...", True, go),
        Check("go-test", "go test ./...", False, go),
    )


@pytest.mark.parametrize(
    ("config", "installed", "found"),
    [
        (".golangci.yml", True, True),
        (".golangci.yaml", True, True),
        (".golangci.toml", True, True),
        (".golangci.json", True, True),
        (".golangci.yml", False, False),
        (None, True, False),
    ],
)
def test_golangci_lint_needs_config_and_binary(
    tmp_path: Path, bin_dir: Path, config: str | None, installed: bool, found: bool
) -> None:
    (tmp_path / "go.mod").write_text("module x\n")
    if config:
        (tmp_path / config).write_text("")
    if installed:
        _install(bin_dir, "golangci-lint")
    lint = Check("golangci-lint", "golangci-lint run", True, (".go",))
    assert (lint in detect(tmp_path)) == found


def test_golangci_lint_runs_between_vet_and_test(tmp_path: Path, bin_dir: Path) -> None:
    (tmp_path / "go.mod").write_text("module x\n")
    (tmp_path / ".golangci.yml").write_text("")
    _install(bin_dir, "golangci-lint")
    assert _names(tmp_path) == ["gofmt", "go-vet", "golangci-lint", "go-test"]


def test_cargo_checks(tmp_path: Path) -> None:
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "x"\n')
    rust = (".rs",)
    assert detect(tmp_path) == (
        Check("cargo-fmt", "cargo fmt --check", True, rust),
        Check("clippy", "cargo clippy --quiet -- -D warnings", True, rust),
        Check("cargo-test", "cargo test --quiet", False, rust),
    )


def test_foundry_checks(tmp_path: Path) -> None:
    (tmp_path / "foundry.toml").write_text("[profile.default]\n")
    sol = (".sol",)
    assert detect(tmp_path) == (
        Check("forge-fmt", "forge fmt --check {files}", False, sol),
        Check("forge-test", "forge test", False, sol),
    )


@pytest.mark.parametrize("installed", [True, False])
def test_shellcheck_only_when_installed(tmp_path: Path, bin_dir: Path, installed: bool) -> None:
    if installed:
        _install(bin_dir, "shellcheck")
    expected = (Check("shellcheck", "shellcheck {files}", False, (".sh",)),) if installed else ()
    assert detect(tmp_path) == expected


def test_detection_order_across_ecosystems(tmp_path: Path, bin_dir: Path) -> None:
    _install(bin_dir, "shellcheck")
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\n")
    _package(tmp_path, lint="eslint .")
    (tmp_path / "go.mod").write_text("module x\n")
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "x"\n')
    (tmp_path / "foundry.toml").write_text("[profile.default]\n")
    assert _names(tmp_path) == [
        "ruff",
        "ruff-format",
        "lint",
        "gofmt",
        "go-vet",
        "go-test",
        "cargo-fmt",
        "clippy",
        "cargo-test",
        "forge-fmt",
        "forge-test",
        "shellcheck",
    ]


def test_a_repo_with_only_build_scripts_keeps_python_checks(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\n")
    _package(tmp_path, build="vite build", start="vite")
    assert _names(tmp_path) == ["ruff", "ruff-format"]


@pytest.mark.parametrize(("has_xdist", "parallel"), [(True, True), (False, False)])
def test_pytest_runs_in_parallel_when_the_environment_has_xdist(
    tmp_path: Path, bin_dir: Path, has_xdist: bool, parallel: bool
) -> None:
    """The fake `uv` answers the import probe as the project's environment would."""
    code = 0 if has_xdist else 1
    executable(bin_dir / "uv", f'case "$*" in *"import xdist"*) exit {code};; *) exit 2;; esac')
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n# pytest-xdist\n')
    (tmp_path / "uv.lock").write_text("")
    (tmp_path / "tests").mkdir()
    (pytest_check,) = [c for c in detect(tmp_path) if c.name == "pytest"]
    assert ("-n auto" in pytest_check.cmd) is parallel


def test_pytest_on_path_stays_serial(tmp_path: Path, bin_dir: Path) -> None:
    """Without a runner, nothing says which interpreter the PATH pytest uses."""
    _install(bin_dir, "pytest", "python")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n')
    (tmp_path / "tests").mkdir()
    (pytest_check,) = [c for c in detect(tmp_path) if c.name == "pytest"]
    assert "-n auto" not in pytest_check.cmd


def _uv_project(root: Path) -> None:
    (root / "pyproject.toml").write_text('[project]\nname = "x"\n')
    (root / "uv.lock").write_text("")
    (root / "tests").mkdir()


def test_a_missing_runner_leaves_pytest_serial(tmp_path: Path) -> None:
    """A `uv.lock` on a machine whose hook PATH has no `uv`."""
    _uv_project(tmp_path)
    (pytest_check,) = [c for c in detect(tmp_path) if c.name == "pytest"]
    assert "-n auto" not in pytest_check.cmd


def test_a_probe_past_its_timeout_leaves_pytest_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hang(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired("uv", 30)

    monkeypatch.setattr(subprocess, "run", hang)
    _uv_project(tmp_path)
    (pytest_check,) = [c for c in detect(tmp_path) if c.name == "pytest"]
    assert "-n auto" not in pytest_check.cmd
