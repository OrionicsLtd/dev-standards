"""Integration tests: the hook runs through its launcher as Claude Code runs it."""

import json
import shutil
import subprocess
import sys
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
    main = _run(_event("Bash", command="git push"))
    event = json.loads(_event("Bash", command="git push")) | {"agent_id": "a1"}
    assert _run(json.dumps(event)).stdout == main.stdout


def test_settings_allow_a_secret_through_the_hook(home: Path) -> None:
    (home / SETTINGS).parent.mkdir()
    (home / SETTINGS).write_text('["~/r".askfirst]\nallowed_secrets = [".env"]\n')
    assert _run(_event("Bash", home / "r", command="cat .env")).stdout == ""
    elsewhere = _run(_event("Bash", home / "s", command="cat .env"))
    assert _reason(elsewhere) == "askfirst: touches a likely secret file: .env"


def test_unreadable_settings_are_named(home: Path) -> None:
    (home / SETTINGS).parent.mkdir()
    (home / SETTINGS).write_text('["/r".askfirst')
    done = _run(_event("Bash", home, command="cat .env"))
    assert _reason(done) == (
        "askfirst: touches a likely secret file: .env; "
        "could not read ~/.claude/dev-standards.toml (TOMLDecodeError)"
    )
    assert _run(_event("Bash", home, command="git status")).stdout == ""


def test_settings_write_asks_through_the_hook(home: Path) -> None:
    path = home / SETTINGS
    done = _run(_event("Write", file_path=str(path), content="x"))
    assert _reason(done) == f"askfirst: touches the dev-standards settings: {path}"
    globbed = _run(_event("Bash", command="echo x > ~/.claude/dev-stan*.toml"))
    assert (
        _reason(globbed) == "askfirst: touches the dev-standards settings: ~/.claude/dev-stan*.toml"
    )


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.email=t@example.com", "-c", "user.name=t")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    _git(path, "commit", "-q", "--allow-empty", "-m", "init")
    return path


def _switch(home: Path, *tables: tuple[Path, bool]) -> None:
    (home / ".claude").mkdir(exist_ok=True)
    text = "".join(f'["{repo}".askfirst]\nenabled = {str(on).lower()}\n' for repo, on in tables)
    (home / SETTINGS).write_text(text)


def test_switched_off_repo_asks_only_for_the_settings(home: Path) -> None:
    repo = _repo(home / "r")
    (repo / "sub").mkdir()
    _switch(home, (repo, False))
    for command in ("rm -rf build", "git push", "cat .env", "cd ~/other && rm -rf x"):
        assert _run(_event("Bash", repo / "sub", command=command)).stdout == ""
    guarded = _run(_event("Bash", repo, command="echo x >> ~/.claude/dev-standards.toml"))
    assert _reason(guarded) == (
        "askfirst: touches the dev-standards settings: ~/.claude/dev-standards.toml"
    )
    unchecked = _run(_event("Bash", repo, command='echo "unterminated'))
    assert _reason(unchecked).startswith(UNCHECKED)


def test_switch_keyed_through_a_symlink(home: Path) -> None:
    repo = _repo(home / "r")
    (home / "link").symlink_to(repo)
    _switch(home, (home / "link", False))
    assert _run(_event("Bash", repo, command="rm -rf build")).stdout == ""


def test_switched_off_repo_covers_its_worktrees(home: Path) -> None:
    repo = _repo(home / "r")
    worktree = home / "wt"
    _git(repo, "worktree", "add", "-q", str(worktree))
    _switch(home, (repo, False))
    assert _run(_event("Bash", worktree, command="rm -rf build")).stdout == ""
    _switch(home, (repo, False), (worktree, True))
    assert "deletes files" in _reason(_run(_event("Bash", worktree, command="rm -rf build")))


def test_askfirst_stays_on_outside_the_repo(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(home / "r")
    other = _repo(home / "other")
    nested = _repo(repo / "nested")
    plain = home / "plain"
    plain.mkdir()
    _switch(home, (repo, False))
    for cwd in (other, nested, plain, home / "missing", None):
        assert "deletes files" in _reason(_run(_event("Bash", cwd, command="rm -rf build")))
    monkeypatch.setenv("PATH", "")
    assert "deletes files" in _reason(_run(_event("Bash", repo, command="rm -rf build")))


def test_bad_switch_keeps_askfirst_on(home: Path) -> None:
    repo = _repo(home / "r")
    (home / ".claude").mkdir()
    (home / SETTINGS).write_text(f'["{repo}".askfirst]\nenabled = "no"\n')
    reason = _reason(_run(_event("Bash", repo, command="rm -rf build")))
    assert reason == (
        "askfirst: deletes files: rm -rf build; "
        "could not read ~/.claude/dev-standards.toml (ValueError)"
    )
