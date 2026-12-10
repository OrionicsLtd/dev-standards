"""Integration tests: the hook runs through its launcher as Claude Code runs it."""

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2]
LAUNCHER = HOOKS / "run_askfirst.py"
UNCHECKED = "askfirst: could not check this call ("
SETTINGS = Path(".claude/dev-standards.toml")


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temp HOME, so the user's own settings never reach a test."""
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def _run(stdin: str, launcher: Path = LAUNCHER) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(launcher)],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _event(tool: str, cwd: Path | None = None, **tool_input: str) -> str:
    event: dict[str, object] = {"tool_name": tool, "tool_input": tool_input}
    if cwd is not None:
        event["cwd"] = str(cwd)
    return json.dumps(event)


def _reason(done: subprocess.CompletedProcess[str]) -> str:
    return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"]


def _ask(reason: str) -> dict[str, dict[str, str]]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }


def test_ask_reply_shape() -> None:
    done = _run(_event("Bash", command="git push"))
    assert done.returncode == 0
    assert json.loads(done.stdout) == _ask("askfirst: changes git state: git push")


def test_reasons_are_joined() -> None:
    done = _run(_event("Bash", command="rm a; cat .env"))
    reason = json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason == "askfirst: deletes files: rm a; touches a likely secret file: .env"


@pytest.mark.parametrize(
    "stdin", [_event("Bash", command="git status"), _event("Read", file_path="a.py")]
)
def test_no_match_prints_nothing(stdin: str) -> None:
    done = _run(stdin)
    assert (done.returncode, done.stdout) == (0, "")


@pytest.mark.parametrize("stdin", ["not json", "[]", _event("Bash", command='echo "unterminated')])
def test_unchecked_call_asks(stdin: str) -> None:
    done = _run(stdin)
    assert done.returncode == 0
    reply = json.loads(done.stdout)["hookSpecificOutput"]
    assert reply["permissionDecision"] == "ask"
    assert reply["permissionDecisionReason"].startswith(UNCHECKED)


def test_broken_install_asks(tmp_path: Path) -> None:
    launcher = tmp_path / LAUNCHER.name
    shutil.copy(LAUNCHER, launcher)
    package = tmp_path / "askfirst"
    package.mkdir()
    (package / "__init__.py").write_text("raise ImportError('broken install')\n")
    done = _run(_event("Bash", command="git status"), launcher)
    assert done.returncode == 0
    assert json.loads(done.stdout) == _ask(f"{UNCHECKED}ImportError)")


def test_subagent_is_asked_too() -> None:
    event = json.loads(_event("Bash", command="git push")) | {"agent_id": "a1"}
    done = _run(json.dumps(event))
    assert json.loads(done.stdout) == _ask("askfirst: changes git state: git push")


@pytest.mark.parametrize("tool_input", ["rm -rf build", ["rm", "-rf", "build"]])
def test_tool_input_that_is_not_an_object_asks(tool_input: object) -> None:
    done = _run(json.dumps({"tool_name": "Bash", "tool_input": tool_input}))
    assert done.returncode == 0
    assert json.loads(done.stdout) == _ask(f"{UNCHECKED}TypeError)")


def _settings(home: Path, text: str) -> None:
    (home / SETTINGS).parent.mkdir(exist_ok=True)
    (home / SETTINGS).write_text(text)


ALLOW_ENV = '["~/r".askfirst]\nallowed_secrets = [".env"]\n'
BROKEN = '["/r".askfirst'


def test_allowed_secret_passes_through_the_hook(home: Path) -> None:
    _settings(home, ALLOW_ENV)
    assert _run(_event("Bash", home / "r", command="cat .env")).stdout == ""


def test_allowed_secret_still_asks_in_another_repo(home: Path) -> None:
    _settings(home, ALLOW_ENV)
    done = _run(_event("Bash", home / "s", command="cat .env"))
    assert _reason(done) == "askfirst: touches a likely secret file: .env"


def test_unreadable_settings_are_named(home: Path) -> None:
    _settings(home, BROKEN)
    done = _run(_event("Bash", home, command="cat .env"))
    assert _reason(done) == (
        "askfirst: touches a likely secret file: .env; "
        "could not read ~/.claude/dev-standards.toml (TOMLDecodeError)"
    )


def test_unreadable_settings_alone_do_not_ask(home: Path) -> None:
    _settings(home, BROKEN)
    assert _run(_event("Bash", home, command="git status")).stdout == ""


def test_settings_that_cannot_be_opened_are_named(home: Path) -> None:
    (home / SETTINGS).mkdir(parents=True)
    done = _run(_event("Bash", home, command="rm -rf build"))
    assert _reason(done) == (
        "askfirst: deletes files: rm -rf build; "
        "could not read ~/.claude/dev-standards.toml (IsADirectoryError)"
    )


def test_settings_write_asks_through_the_hook(home: Path) -> None:
    path = home / SETTINGS
    done = _run(_event("Write", file_path=str(path), content="x"))
    assert _reason(done) == f"askfirst: touches the dev-standards settings: {path}"


def test_settings_glob_asks_through_the_hook() -> None:
    done = _run(_event("Bash", command="echo x > ~/.claude/dev-stan*.toml"))
    assert _reason(done) == (
        "askfirst: touches the dev-standards settings: ~/.claude/dev-stan*.toml"
    )


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.email=t@example.com", "-c", "user.name=t")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    _git(path, "commit", "-q", "--allow-empty", "-m", "init")
    return path


def _plain(path: Path) -> Path:
    path.mkdir()
    return path


def _switch(home: Path, *tables: tuple[Path, bool]) -> None:
    _settings(
        home, "".join(f'["{repo}".askfirst]\nenabled = {str(on).lower()}\n' for repo, on in tables)
    )


@pytest.fixture
def switched_off(home: Path) -> Path:
    """A git repo with askfirst switched off for it."""
    repo = _repo(home / "r")
    _switch(home, (repo, False))
    return repo


@pytest.mark.parametrize(
    "command", ["rm -rf build", "git push", "cat .env", "cd ~/other && rm -rf x"]
)
def test_switched_off_repo_lets_guarded_calls_through(switched_off: Path, command: str) -> None:
    sub = _plain(switched_off / "sub")
    assert _run(_event("Bash", sub, command=command)).stdout == ""


def test_switched_off_repo_still_guards_the_settings(switched_off: Path) -> None:
    done = _run(_event("Bash", switched_off, command="echo x >> ~/.claude/dev-standards.toml"))
    assert _reason(done) == (
        "askfirst: touches the dev-standards settings: ~/.claude/dev-standards.toml"
    )


def test_switched_off_repo_still_asks_for_unchecked_calls(switched_off: Path) -> None:
    done = _run(_event("Bash", switched_off, command='echo "unterminated'))
    assert _reason(done).startswith(UNCHECKED)


def test_switch_keyed_through_a_symlink(home: Path) -> None:
    repo = _repo(home / "r")
    (home / "link").symlink_to(repo)
    _switch(home, (home / "link", False))
    assert _run(_event("Bash", repo, command="rm -rf build")).stdout == ""


def test_switched_off_repo_covers_its_worktrees(home: Path, switched_off: Path) -> None:
    worktree = home / "wt"
    _git(switched_off, "worktree", "add", "-q", str(worktree))
    assert _run(_event("Bash", worktree, command="rm -rf build")).stdout == ""


def test_worktree_switch_overrides_its_repo(home: Path, switched_off: Path) -> None:
    worktree = home / "wt"
    _git(switched_off, "worktree", "add", "-q", str(worktree))
    _switch(home, (switched_off, False), (worktree, True))
    done = _run(_event("Bash", worktree, command="rm -rf build"))
    assert _reason(done) == "askfirst: deletes files: rm -rf build"


@pytest.mark.parametrize(
    "place",
    [
        pytest.param(lambda repo: _repo(repo.parent / "other"), id="another repo"),
        pytest.param(lambda repo: _repo(repo / "nested"), id="nested repo"),
        pytest.param(lambda repo: _plain(repo.parent / "plain"), id="plain directory"),
        pytest.param(lambda repo: repo.parent / "missing", id="missing directory"),
        pytest.param(lambda repo: None, id="no cwd"),
    ],
)
def test_askfirst_stays_on_outside_the_repo(
    switched_off: Path, place: Callable[[Path], Path | None]
) -> None:
    done = _run(_event("Bash", place(switched_off), command="rm -rf build"))
    assert _reason(done) == "askfirst: deletes files: rm -rf build"


def test_askfirst_stays_on_when_git_is_missing(
    switched_off: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "")
    done = _run(_event("Bash", switched_off, command="rm -rf build"))
    assert _reason(done) == "askfirst: deletes files: rm -rf build"


def test_bad_switch_keeps_askfirst_on(home: Path) -> None:
    repo = _repo(home / "r")
    _settings(home, f'["{repo}".askfirst]\nenabled = "no"\n')
    reason = _reason(_run(_event("Bash", repo, command="rm -rf build")))
    assert reason == (
        "askfirst: deletes files: rm -rf build; "
        "could not read ~/.claude/dev-standards.toml (ValueError)"
    )
