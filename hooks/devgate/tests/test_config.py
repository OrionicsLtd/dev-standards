"""Integration tests: which of the user's settings reach a repository's config."""

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from devgate import config


@pytest.fixture
def repo(tmp_path: Path, make_repo: Callable[[Path], Path]) -> Path:
    return make_repo(tmp_path / "r")


@pytest.fixture
def worktree(repo: Path, tmp_path: Path) -> Path:
    path = tmp_path / "wt"
    subprocess.run(
        ["git", "worktree", "add", "-q", str(path)], cwd=repo, check=True, capture_output=True
    )
    return path


def _settings(home: Path, text: str) -> None:
    (home / ".claude/dev-standards.toml").write_text(text)


def test_user_settings_apply_to_their_repo(home: Path, repo: Path) -> None:
    _settings(home, f'["{repo}".devgate]\nmax_lines = 50\nenabled = false\n')
    loaded = config.load(repo)
    assert (loaded.max_lines, loaded.enabled) == (50, False)


def test_a_home_relative_key_names_the_repo(home: Path, make_repo: Callable[[Path], Path]) -> None:
    repo = make_repo(home / "code/r")
    _settings(home, '["~/code/r".devgate]\nmax_lines = 50\n')
    assert config.load(repo).max_lines == 50


def test_the_repo_file_is_ignored(home: Path, repo: Path) -> None:
    (repo / ".claude").mkdir()
    (repo / ".claude/devgate.toml").write_text("enabled = false\nmax_lines = 50\n")
    loaded = config.load(repo)
    assert (loaded.enabled, loaded.max_lines) == (True, 400)


def test_other_repos_and_other_hooks_are_ignored(
    home: Path, repo: Path, tmp_path: Path, make_repo: Callable[[Path], Path]
) -> None:
    other = make_repo(tmp_path / "other")
    _settings(
        home,
        f'["{other}".devgate]\nenabled = false\n'
        f'["{repo}".askfirst]\nallowed_secrets = [".env"]\n'
        '["relative".askfirst]\nallowed_secrets = [".env"]\n',
    )
    assert config.load(repo).enabled


def test_a_worktree_takes_its_repo_settings(home: Path, repo: Path, worktree: Path) -> None:
    _settings(home, f'["{repo}".devgate]\nmax_lines = 50\nenabled = false\n')
    loaded = config.load(worktree)
    assert (loaded.max_lines, loaded.enabled) == (50, False)


def test_a_worktrees_own_settings_go_on_top_of_its_repos(
    home: Path, repo: Path, worktree: Path
) -> None:
    _settings(
        home,
        f'["{worktree}".devgate]\nmax_lines = 60\n'
        f'["{repo}".devgate]\nmax_lines = 50\nenabled = false\n',
    )
    loaded = config.load(worktree)
    assert (loaded.max_lines, loaded.enabled) == (60, False)


def test_a_worktrees_own_settings_leave_its_repo_alone(
    home: Path, repo: Path, worktree: Path
) -> None:
    _settings(home, f'["{worktree}".devgate]\nmax_lines = 60\n["{repo}".devgate]\nmax_lines = 50\n')
    assert config.load(repo).max_lines == 50


def test_no_settings_file_gives_the_defaults(home: Path, repo: Path) -> None:
    loaded = config.load(repo)
    assert (loaded.enabled, loaded.max_lines, loaded.review_threshold) == (True, 400, 200)


def test_a_malformed_table_for_this_repo_raises(home: Path, repo: Path) -> None:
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
def test_mistakes_outside_this_repo_are_left_alone(
    home: Path, repo: Path, tmp_path: Path, text: str
) -> None:
    _settings(home, text.format(other=tmp_path / "other") + f'["{repo}".devgate]\nmax_lines = 50\n')
    assert config.load(repo).max_lines == 50


def test_mjs_counts_as_code() -> None:
    assert {".mjs", ".cjs", ".mts", ".cts"} <= set(config.CODE_SUFFIXES)


def test_settings_checks_take_suffixes(home: Path, repo: Path) -> None:
    (repo / "pyproject.toml").write_text("[tool.ruff]\n")
    _settings(
        home,
        f'[["{repo}".devgate.checks]]\nname = "l"\ncmd = "x {{files}}"\nsuffixes = [".ts"]\n',
    )
    assert config.load(repo).checks == (config.Check("l", "x {files}", False, (".ts",)),)


@pytest.mark.parametrize("suffixes", ['".ts"', "[1]"])
def test_bad_suffixes_raise(home: Path, repo: Path, suffixes: str) -> None:
    _settings(home, f'[["{repo}".devgate.checks]]\nname = "l"\ncmd = "x"\nsuffixes = {suffixes}\n')
    with pytest.raises(ValueError):
        config.load(repo)
