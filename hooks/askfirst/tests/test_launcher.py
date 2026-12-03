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


def _run(stdin: str, launcher: Path = LAUNCHER) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(launcher)],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _event(tool: str, **tool_input: str) -> str:
    return json.dumps({"tool_name": tool, "tool_input": tool_input})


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
