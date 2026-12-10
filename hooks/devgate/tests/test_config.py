"""Integration tests: which of the user's settings reach a repository's config."""

import subprocess
from pathlib import Path

import pytest

from devgate import config


@pytest.fixture
def home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(path))
    (path / ".claude").mkdir()
    return path


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(
        path,
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "init",
    )
    return path


def _settings(home: Path, text: str) -> None:
    (home / ".claude/dev-standards.toml").write_text(text)


def test_user_settings_apply_to_their_repo(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "r")
    _settings(home, f'["{repo}".devgate]\nmax_lines = 50\nenabled = false\n')
    loaded = config.load(repo)
    assert (loaded.max_lines, loaded.enabled) == (50, False)


def test_a_home_relative_key_names_the_repo(home: Path) -> None:
    repo = _repo(home / "code/r")
    _settings(home, '["~/code/r".devgate]\nmax_lines = 50\n')
    assert config.load(repo).max_lines == 50


def test_the_repo_file_is_ignored(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "r")
    (repo / ".claude").mkdir()
    (repo / ".claude/devgate.toml").write_text("enabled = false\nmax_lines = 50\n")
    loaded = config.load(repo)
    assert (loaded.enabled, loaded.max_lines) == (True, 400)


def test_other_repos_and_other_hooks_are_ignored(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "r")
    other = _repo(tmp_path / "other")
    _settings(
        home,
        f'["{other}".devgate]\nenabled = false\n'
        f'["{repo}".askfirst]\nallowed_secrets = [".env"]\n'
        '["relative".askfirst]\nallowed_secrets = [".env"]\n',
    )
    assert config.load(repo).enabled


def test_a_worktree_takes_its_repo_settings_under_its_own(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "r")
    worktree = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", str(worktree))
    _settings(home, f'["{repo}".devgate]\nmax_lines = 50\nenabled = false\n')
    assert (config.load(worktree).max_lines, config.load(worktree).enabled) == (50, False)
    _settings(
        home,
        f'["{worktree}".devgate]\nmax_lines = 60\n'
        f'["{repo}".devgate]\nmax_lines = 50\nenabled = false\n',
    )
    loaded = config.load(worktree)
    assert (loaded.max_lines, loaded.enabled) == (60, False)
    assert config.load(repo).max_lines == 50


def test_no_settings_file_gives_the_defaults(home: Path, tmp_path: Path) -> None:
    loaded = config.load(_repo(tmp_path / "r"))
    assert (loaded.enabled, loaded.max_lines, loaded.review_threshold) == (True, 400, 200)


def test_a_malformed_table_for_this_repo_raises(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "r")
    _settings(home, f'["{repo}"]\ndevgate = 1\n')
    with pytest.raises(ValueError):
        config.load(repo)


@pytest.mark.parametrize(
    "text",
    [
        '["relative".devgate]\nenabled = false\n',
        "enabled = 1\n",
        '["{other}"]\ndevgate = 1\n',
    ],
)
def test_mistakes_outside_this_repo_are_left_alone(home: Path, tmp_path: Path, text: str) -> None:
    repo = _repo(tmp_path / "r")
    _settings(home, text.format(other=tmp_path / "other") + f'["{repo}".devgate]\nmax_lines = 50\n')
    assert config.load(repo).max_lines == 50


def test_mjs_counts_as_code() -> None:
    assert {".mjs", ".cjs", ".mts", ".cts"} <= set(config.CODE_SUFFIXES)


def test_settings_checks_take_suffixes(home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "r")
    (repo / "pyproject.toml").write_text("[tool.ruff]\n")
    _settings(
        home,
        f'[["{repo}".devgate.checks]]\nname = "l"\ncmd = "x {{files}}"\nsuffixes = [".ts"]\n',
    )
    assert config.load(repo).checks == (config.Check("l", "x {files}", False, (".ts",)),)


@pytest.mark.parametrize("suffixes", ['".ts"', "[1]"])
def test_bad_suffixes_raise(home: Path, tmp_path: Path, suffixes: str) -> None:
    repo = _repo(tmp_path / "r")
    _settings(home, f'[["{repo}".devgate.checks]]\nname = "l"\ncmd = "x"\nsuffixes = {suffixes}\n')
    with pytest.raises(ValueError):
        config.load(repo)
