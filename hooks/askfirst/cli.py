"""Hook entry point: read the PreToolUse event on stdin and ask when the call could do damage."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import allow
from .rules import SETTINGS, reasons

PREFIX = "askfirst: "
SETTINGS_PATH = Path(".claude") / allow.SETTINGS_NAME
GIT_TIMEOUT = 2


def ask(reason: str) -> dict[str, Any]:
    """The reply that makes Claude Code ask the user before the call runs."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"{PREFIX}{reason}",
        }
    }


def _settings(home: Path) -> tuple[allow.Settings, tuple[str, ...]]:
    """The user's settings, and the reason to add when they can't be used."""
    try:
        return allow.parse((home / SETTINGS_PATH).read_text(), str(home)), ()
    except FileNotFoundError:
        return allow.Settings(), ()
    except (OSError, ValueError) as error:
        return allow.Settings(), (f"could not read ~/{SETTINGS_PATH} ({type(error).__name__})",)


def _roots(cwd: str) -> tuple[str, ...]:
    """The main checkout and the working tree `cwd` is in; nothing when git can't say."""
    command = ["git", "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"]
    try:
        done = subprocess.run(
            command, cwd=cwd, capture_output=True, text=True, timeout=GIT_TIMEOUT, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    lines = done.stdout.splitlines()
    if len(lines) != 2:
        return ()
    toplevel, common = lines
    return os.path.realpath(os.path.dirname(common)), os.path.realpath(toplevel)


def _switched_off(settings: allow.Settings, cwd: str | None) -> bool:
    if not settings.switches or cwd is None:
        return False
    return not settings.resolved(os.path.realpath).enabled(_roots(cwd))


def _reasons(stdin: str) -> tuple[str, ...]:
    event = json.loads(stdin)
    if not isinstance(event, dict):
        raise TypeError("the event is not a JSON object")
    tool_input = event.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        raise TypeError("tool_input is not a JSON object")
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else None
    home = Path.home()
    settings, problem = _settings(home)
    allowance = allow.Allowance(settings.files, str(home), cwd)
    found = reasons(str(event.get("tool_name", "")), tool_input, allowance)
    if found and _switched_off(settings, cwd):
        # Only the settings guard survives, or a switched-off session could switch others off.
        found = tuple(reason for reason in found if reason.partition(": ")[0] == SETTINGS)
    return (*found, *problem) if found else ()


def main() -> int:
    """Answer one event. Every failure asks rather than lets the call run unchecked, and the
    exit code stays 0: exit 2 would block the call outright, which this hook never does."""
    try:
        found = _reasons(sys.stdin.read())
    except Exception as error:  # noqa: BLE001 - a call the hook cannot read must still ask
        found = (f"could not check this call ({type(error).__name__})",)
    if found:
        print(json.dumps(ask("; ".join(found))))
    return 0
