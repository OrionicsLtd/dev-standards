"""Hook entry points: read the event from stdin, act on the repository, answer on stdout."""

import json
import sys
from collections import Counter
from datetime import date
from functools import partial
from pathlib import Path

from . import checks, config, gate, state, worktree
from .diff import added_lines, find_root, line_keys, snapshot


def _change(root: Path, settings: config.Config) -> Counter[str]:
    """Added lines of the change as it stands that count toward review."""
    return added_lines(snapshot(root).files, settings.review_suffixes)


def _session_start(root: Path, event: dict) -> dict:
    """Record what was already uncommitted, so the session answers only for its own changes, and
    show the split backlog so oversized files stay in view without blocking any turn."""
    settings = config.load(root)
    if state.load_session(root, event["session_id"]) is None:
        baseline = _change(root, settings)
        session = state.Session(
            baseline=dict(baseline), modules=worktree.package_counts(root, settings)
        )
        state.save_session(root, event["session_id"], session)
    backlog = _current_backlog(root, settings.max_lines)
    if not backlog:
        return {}
    listed = "; ".join(f"{path} ({e['lines']} lines, since {e['since']})" for path, e in backlog)
    note = (
        f"devgate split backlog -- over {settings.max_lines} lines and still growing; split one "
        f"before adding to it: {listed}"
    )
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": note}}


def _current_backlog(root: Path, max_lines: int) -> list[tuple[str, dict]]:
    """The backlog less files that were split or removed since, with their current lengths."""
    entries: dict[str, dict] = {}
    for path, entry in state.backlog(root).items():
        try:
            lines = len((root / path).read_text().splitlines())
        except (OSError, UnicodeDecodeError):
            continue
        if lines > max_lines:
            entries[path] = {**entry, "lines": lines}
    state.save_backlog(root, entries)
    return sorted(entries.items(), key=lambda kv: -kv[1]["lines"])


def _edit(root: Path, event: dict) -> dict:
    """Record the lines an Edit or Write adds and removes, so the session answers for its own lines
    and not for those another session sharing the checkout adds. Shell edits are not seen."""
    tool_input = event.get("tool_input", {})
    try:
        path = Path(tool_input["file_path"]).resolve().relative_to(root.resolve()).as_posix()
    except (KeyError, ValueError):
        return {}
    response = event.get("tool_response") or {}
    if response.get("type") == "create":
        # A Write that creates a file reports an empty patch.
        state.record_written(
            root, event["session_id"], line_keys(path, tool_input["content"].splitlines())
        )
        return {}
    lines = [line for hunk in response.get("structuredPatch", []) for line in hunk["lines"]]
    added = line_keys(path, (line[1:] for line in lines if line.startswith("+")))
    removed = line_keys(path, (line[1:] for line in lines if line.startswith("-")))
    state.record_written(root, event["session_id"], added, removed)
    return {}


def _review_start(root: Path, event: dict, now: float) -> dict:
    """Record the change a background reviewer was launched on, so edits made while it runs stay
    unreviewed. A foreground reviewer holds the session until it reports, so it needs no record."""
    response = event.get("tool_response")
    if not isinstance(response, dict) or response.get("status") != "async_launched":
        return {}
    if gate.is_reviewer(event.get("tool_input", {}).get("subagent_type", "")):
        settings = config.load(root)
        state.start_review(root, response["agentId"], _change(root, settings), now)
    return {}


def _subagent_stop(root: Path, event: dict, now: float) -> dict:
    """Add the lines the reviewer was given to the reviewed set. A reviewer may end on a tool call
    rather than text, so its final message is not required. Without a launch record (a foreground
    run, or no PostToolUse hook) the change as it stands now is what it saw."""
    if gate.is_reviewer(event.get("agent_type", "")):
        settings = config.load(root)
        current = _change(root, settings)
        agent_id = event.get("agent_id", "")
        seen = state.finish_review(root, agent_id, now, settings.review_expiry)
        state.stamp_reviewed(root, current if seen is None else seen, current)
    return {}


def _gather(
    root: Path, scope: gate.Scope, session: state.Session, settings: config.Config
) -> gate.Facts:
    """Read what the decision needs for this scope; checks re-run only when code changed since
    they passed."""
    if not scope.own:
        return gate.Facts()
    results: tuple[checks.Result, ...] = ()
    if scope.fingerprint != session.checked:
        changed = tuple(sorted(file.path for file in scope.mine if (root / file.path).is_file()))
        results = tuple(checks.run_all(settings.checks, root, changed, settings.timeout))
    return gate.Facts(
        results=results,
        lengths=worktree.lengths(root, scope.touched),
        modules=worktree.module_counts(root, scope.created, settings),
        reviewed=state.reviewed(root),
    )


def _stop(root: Path, event: dict, now: float) -> dict:
    """Block the stop while checks fail, review is missing or the report lacks its evidence."""
    settings = config.load(root)
    if not settings.enabled:
        return {}
    snap = snapshot(root)
    session = state.load_session(root, event["session_id"])
    if session is None:
        # A session the gate never saw start: adopt its current change rather than judge it.
        baseline = dict(added_lines(snap.files, settings.review_suffixes))
        modules = worktree.package_counts(root, settings)
        adopted = state.Session(baseline, snap.fingerprint, modules=modules)
        state.save_session(root, event["session_id"], adopted)
        return {}
    written = state.written(root, event["session_id"])
    scope = gate.scope(snap, session, written, settings)
    decision = gate.Decision()
    if scope is not None:
        facts = _gather(root, scope, session, settings)
        message = event.get("last_assistant_message", "")
        reviewing = state.reviewing(root, now, settings.review_expiry)
        decision = gate.evaluate(scope, facts, session, settings, message, reviewing)
        state.note_oversized(root, decision.oversized, date.fromtimestamp(now).isoformat())
    session, reply = gate.settle(session, decision, snap.fingerprint, settings.max_blocks)
    state.save_session(root, event["session_id"], session)
    return reply


def main(argv: list[str], now: float) -> int:
    """Dispatch one hook event at `now`, in seconds since the epoch; never fail the session
    because the gate itself broke."""
    handlers = {
        "stop": partial(_stop, now=now),
        "session-start": _session_start,
        "edit": _edit,
        "review-start": partial(_review_start, now=now),
        "subagent-stop": partial(_subagent_stop, now=now),
    }
    try:
        event = json.load(sys.stdin)
        root = find_root(Path(event.get("cwd") or "."))
        if root is None:
            return 0
        reply = handlers[argv[1]](root, event)
    except Exception as error:  # noqa: BLE001 - a broken gate must not wedge the session
        print(f"devgate: {type(error).__name__}: {error}", file=sys.stderr)
        return 0
    if reply:
        print(json.dumps(reply))
    return 0
