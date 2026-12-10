"""Hook entry point: read the PreToolUse event on stdin and ask when the call could do damage."""

import json
import sys
from pathlib import Path
from typing import Any

from . import allow
from .rules import reasons

PREFIX = "askfirst: "
SETTINGS_PATH = Path(".claude") / allow.SETTINGS_NAME


def ask(reason: str) -> dict[str, Any]:
    """The reply that makes Claude Code ask the user before the call runs."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"{PREFIX}{reason}",
        }
    }


def _allowed(home: Path) -> tuple[frozenset[str], tuple[str, ...]]:
    """The allowed secret files, and the reason to add when the settings can't be used."""
    try:
        return allow.parse((home / SETTINGS_PATH).read_text(), str(home)), ()
    except FileNotFoundError:
        return frozenset(), ()
    except (OSError, ValueError) as error:
        return frozenset(), (f"could not read ~/{SETTINGS_PATH} ({type(error).__name__})",)


def _reasons(stdin: str) -> tuple[str, ...]:
    event = json.loads(stdin)
    if not isinstance(event, dict):
        raise TypeError("the event is not a JSON object")
    tool_input = event.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        raise TypeError("tool_input is not a JSON object")
    cwd = event.get("cwd")
    home = Path.home()
    files, problem = _allowed(home)
    allowance = allow.Allowance(files, str(home), cwd if isinstance(cwd, str) else None)
    found = reasons(str(event.get("tool_name", "")), tool_input, allowance)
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
