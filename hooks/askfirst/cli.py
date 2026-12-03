"""Hook entry point: read the PreToolUse event on stdin and ask when the call could do damage."""

import json
import sys
from typing import Any

from .rules import reasons

PREFIX = "askfirst: "


def ask(reason: str) -> dict[str, Any]:
    """The reply that makes Claude Code ask the user before the call runs."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"{PREFIX}{reason}",
        }
    }


def _reasons(stdin: str) -> tuple[str, ...]:
    event = json.loads(stdin)
    if not isinstance(event, dict):
        raise TypeError("the event is not a JSON object")
    tool_input = event.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        raise TypeError("tool_input is not a JSON object")
    return reasons(str(event.get("tool_name", "")), tool_input)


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
