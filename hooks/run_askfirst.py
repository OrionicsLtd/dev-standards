"""Launch the askfirst package by path; if it cannot even load, ask rather than let the call run."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from askfirst.cli import main

    code = main()
except BaseException as error:  # noqa: BLE001 - a guard that cannot run must ask, not fail open
    # Built here, not imported, because the package may be what failed to load.
    reason = f"askfirst: could not check this call ({type(error).__name__})"
    reply = {"hookEventName": "PreToolUse", "permissionDecision": "ask"}
    print(json.dumps({"hookSpecificOutput": reply | {"permissionDecisionReason": reason}}))
    code = 0
sys.exit(code)
