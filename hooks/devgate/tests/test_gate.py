"""Integration tests: hook events against a scratch git repository."""

import dataclasses
import difflib
import io
import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest
from devgate_builders import executable

from devgate import cli, state
from devgate.diff import snapshot

PASSING_REPORT = "Ran pytest.\nNot verified: nothing"
LAUNCHER = Path(__file__).resolve().parents[2] / "run_devgate.py"
NOW = 1_800_000_000.0
REVIEW_EXPIRY = 600
EXPIRING = f"checks = []\nreview_threshold = 5\nreview_expiry = {REVIEW_EXPIRY}\n"

pytestmark = pytest.mark.usefixtures("home")


def _configure(repo: Path, settings: str) -> None:
    """Give `repo` these devgate settings in the user's shared settings file."""
    text = settings.replace("[[checks]]", f'[["{repo}".devgate.checks]]')
    (Path.home() / ".claude/dev-standards.toml").write_text(f'["{repo}".devgate]\n{text}')


@pytest.fixture
def repo(tmp_path: Path, make_repo: Callable[[Path], Path]) -> Path:
    path = make_repo(tmp_path / "repo")
    _configure(path, "checks = []\nreview_threshold = 5\n")
    return path


def _fire(
    monkeypatch: pytest.MonkeyPatch, hook: str, repo: Path, now: float = NOW, **fields: object
) -> dict:
    event = {"session_id": "s1", "cwd": str(repo), **fields}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert cli.main(["devgate", hook], now) == 0
    return json.loads(out.getvalue() or "{}")


def _write(
    monkeypatch: pytest.MonkeyPatch, repo: Path, name: str, content: str, session_id: str = "s1"
) -> None:
    """Write a file the way a session's Write tool does, firing the edit hook after it."""
    target = repo / name
    if target.exists():
        diff = difflib.unified_diff(target.read_text().splitlines(), content.splitlines(), n=0)
        lines = [line for line in diff if not line.startswith(("---", "+++", "@@"))]
        response = {"type": "update", "structuredPatch": [{"lines": lines}]}
    else:
        response = {"type": "create", "structuredPatch": []}
    target.write_text(content)
    tool_input = {"file_path": str(target), "content": content}
    _fire(
        monkeypatch,
        "edit",
        repo,
        session_id=session_id,
        tool_input=tool_input,
        tool_response=response,
    )


def test_preexisting_changes_are_baseline(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "app.py").write_text("x = 1\n" + _lines(0, 10))
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    assert _fire(monkeypatch, "stop", repo, last_assistant_message="done") == {}


def test_review_then_evidence_then_pass(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + "".join(f"y{i} = {i}\n" for i in range(10)))
    first = _fire(monkeypatch, "stop", repo, last_assistant_message="done")
    assert first["decision"] == "block" and "diff-reviewer" in first["reason"]
    _fire(monkeypatch, "subagent-stop", repo, agent_type="diff-reviewer")
    second = _fire(monkeypatch, "stop", repo, last_assistant_message="done")
    assert "Not verified" in second["reason"]
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}
    assert _fire(monkeypatch, "stop", repo, last_assistant_message="chat") == {}


def _edit(monkeypatch: pytest.MonkeyPatch, repo: Path, name: str, lines: list[str]) -> None:
    """Fire the edit hook as an Edit tool reports a change already made to the file."""
    tool_input = {"file_path": str(repo / name)}
    response = {"structuredPatch": [{"lines": lines}]}
    _fire(monkeypatch, "edit", repo, tool_input=tool_input, tool_response=response)


def _launch(
    monkeypatch: pytest.MonkeyPatch,
    repo: Path,
    agent_id: str = "a1",
    agent: str = "diff-reviewer",
    status: str = "async_launched",
) -> None:
    response = {"status": status, "agentId": agent_id}
    tool_input = {"subagent_type": agent}
    _fire(monkeypatch, "review-start", repo, tool_input=tool_input, tool_response=response)


def _report(
    monkeypatch: pytest.MonkeyPatch, repo: Path, agent_id: str = "a1", agent: str = "diff-reviewer"
) -> None:
    _fire(monkeypatch, "subagent-stop", repo, agent_type=agent, agent_id=agent_id)


def _lines(start: int, count: int) -> str:
    return "".join(f"y{i} = {i}\n" for i in range(start, start + count))


def test_lines_added_while_a_review_runs_stay_unreviewed(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _launch(monkeypatch, repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 16))
    _report(monkeypatch, repo)
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message="done")["reason"]
    assert reason.startswith("6 added lines have not been independently reviewed")


def test_the_plugin_scoped_reviewer_counts_as_review(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _launch(monkeypatch, repo, agent="dev-standards:diff-reviewer")
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 16))
    _report(monkeypatch, repo, agent="dev-standards:diff-reviewer")
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message="done")["reason"]
    assert reason.startswith("6 added lines have not been independently reviewed")


def test_another_plugins_reviewer_does_not_count(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _report(monkeypatch, repo, agent="other-plugin:diff-reviewer")
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message="done")["reason"]
    assert reason.startswith("10 added lines have not been independently reviewed")


def test_a_running_review_lets_the_turn_end_until_it_reports(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _launch(monkeypatch, repo)
    waiting = _fire(monkeypatch, "stop", repo, last_assistant_message="review started")
    assert "decision" not in waiting and "still running" in waiting["systemMessage"]
    _report(monkeypatch, repo)
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message="done")
    assert "Not verified" in reply["reason"]


def test_an_abandoned_review_stops_counting_as_running(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(repo, EXPIRING)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _launch(monkeypatch, repo)
    reply = _fire(monkeypatch, "stop", repo, NOW + REVIEW_EXPIRY, last_assistant_message="done")
    assert "diff-reviewer" in reply["reason"]


def test_a_review_outliving_the_expiry_still_counts_for_its_launch(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(repo, EXPIRING)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _launch(monkeypatch, repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 16))
    later = NOW + REVIEW_EXPIRY
    _fire(monkeypatch, "subagent-stop", repo, later, agent_type="diff-reviewer", agent_id="a1")
    reason = _fire(monkeypatch, "stop", repo, later, last_assistant_message="done")["reason"]
    assert reason.startswith("6 added lines have not been independently reviewed")


@pytest.mark.parametrize(
    ("elapsed", "running"), [(REVIEW_EXPIRY - 1, True), (REVIEW_EXPIRY, False)]
)
def test_a_review_past_its_expiry_stops_counting_as_running(
    repo: Path, monkeypatch: pytest.MonkeyPatch, elapsed: int, running: bool
) -> None:
    _configure(repo, EXPIRING)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _launch(monkeypatch, repo)
    reply = _fire(monkeypatch, "stop", repo, NOW + elapsed, last_assistant_message="done")
    assert ("still running" in reply.get("systemMessage", "")) is running
    assert ("diff-reviewer` agent" in reply.get("reason", "")) is not running


def test_the_backlog_date_is_the_day_of_now(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    big = "".join(f"v{i} = {i}\n" for i in range(450))
    (repo / "big.py").write_text(big)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "big"], cwd=repo, check=True)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "big.py", big + "".join(f"w{i} = {i}\n" for i in range(30)))
    noon = datetime(2026, 3, 4, 12).timestamp()
    _fire(monkeypatch, "stop", repo, noon, last_assistant_message="done")
    assert state.backlog(repo)["big.py"]["since"] == "2026-03-04"


def test_each_report_stamps_its_own_launch_in_any_order(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _launch(monkeypatch, repo, agent_id="early")
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 16))
    _launch(monkeypatch, repo, agent_id="late")
    _launch(monkeypatch, repo, agent_id="never-reports")
    _report(monkeypatch, repo, agent_id="late")
    _report(monkeypatch, repo, agent_id="early")
    assert sum(state.reviewed(repo).values()) == 16
    waiting = _fire(monkeypatch, "stop", repo, last_assistant_message="x")
    assert "still running" in waiting["systemMessage"]


def test_foreground_and_other_launches_are_not_recorded(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _launch(monkeypatch, repo, agent="Explore")
    _launch(monkeypatch, repo, agent_id="fg", status="completed")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message="done")
    assert "diff-reviewer" in reply["reason"]
    _report(monkeypatch, repo, agent_id="fg")
    assert "Not verified" in _fire(monkeypatch, "stop", repo, last_assistant_message="x")["reason"]


def test_a_review_launched_before_any_code_does_not_cover_later_code(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _launch(monkeypatch, repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 10))
    _report(monkeypatch, repo)
    assert "diff-reviewer" in _fire(monkeypatch, "stop", repo, last_assistant_message="x")["reason"]


def test_concurrent_launches_and_reports_are_all_recorded(repo: Path) -> None:
    lines = Counter({f"app.py\0y{i}": 1 for i in range(8)})

    def launch(index: int) -> None:
        state.start_review(repo, f"a{index}", lines, 0.0)

    def report(index: int) -> None:
        state.stamp_reviewed(repo, Counter({f"app.py\0y{index}": 1}), lines)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(launch, range(8)))
        list(pool.map(report, range(8)))
    assert all(state.finish_review(repo, f"a{i}", 0.0, 60) for i in range(8))
    assert state.reviewed(repo) == lines


def test_backlog_keeps_the_day_a_file_was_first_seen(repo: Path) -> None:
    state.note_oversized(repo, {"big.py": 450}, "2026-01-05")
    state.note_oversized(repo, {"big.py": 470, "new.py": 410}, "2026-02-09")
    assert state.backlog(repo) == {
        "big.py": {"lines": 470, "since": "2026-01-05"},
        "new.py": {"lines": 410, "since": "2026-02-09"},
    }


def test_other_subagents_do_not_stamp(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1\n" + "".join(f"y{i} = {i}\n" for i in range(10)))
    _fire(monkeypatch, "subagent-stop", repo, agent_type="Explore", last_assistant_message="ok")
    assert "diff-reviewer" in _fire(monkeypatch, "stop", repo, last_assistant_message="x")["reason"]


def test_style_blocks_and_gives_up_after_limit(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 1  # as requested by the user\n")
    for _ in range(3):
        reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
        assert "app.py:1" in reply["reason"]
    final = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "gave up" in final["systemMessage"]


def test_failing_check_blocks_with_its_output(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = (
        'review_threshold = 999\n[[checks]]\nname = "lint"\ncmd = "sh -c \'echo bad; exit 1\'"\n'
    )
    _configure(repo, config)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "app.py", "x = 2\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "`lint` failed" in reply["reason"]


def test_outside_a_repository_is_silent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _fire(monkeypatch, "stop", tmp_path, last_assistant_message="x") == {}


def test_growing_oversized_files_go_on_a_backlog_not_into_the_block(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big = "".join(f"v{i} = {i}\n" for i in range(450))
    (repo / "big.py").write_text(big)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "big"], cwd=repo, check=True)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "big.py", big + "".join(f"w{i} = {i}\n" for i in range(30)))
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message="done")
    assert "diff-reviewer" in reply["reason"] and "big.py (480" not in reply["reason"]
    # The next session is told, until the file is split.
    shown = _fire(monkeypatch, "session-start", repo, session_id="s2")
    assert "big.py (480 lines, since" in shown["hookSpecificOutput"]["additionalContext"]
    (repo / "big.py").write_text("v = 1\n")
    assert _fire(monkeypatch, "session-start", repo, session_id="s3") == {}


def test_a_deleted_file_leaves_the_backlog(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state.note_oversized(repo, {"gone.py": 450}, "2026-01-05")
    assert _fire(monkeypatch, "session-start", repo) == {}
    assert state.backlog(repo) == {}


def test_markdown_does_not_count_toward_review(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "notes.md", "".join(f"line {i}\n" for i in range(50)))
    assert _fire(monkeypatch, "stop", repo, last_assistant_message="done") == {}
    _write(monkeypatch, repo, "app.py", "x = 1\ny = 2\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message="done")
    assert "Not verified" in reply["reason"]


def test_lines_another_session_writes_are_not_this_sessions(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _fire(monkeypatch, "session-start", repo, session_id="s2")
    _write(monkeypatch, repo, "tool.py", "# as requested by the user\n" + _lines(0, 10), "s2")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message="audit done") == {}
    reply = _fire(monkeypatch, "stop", repo, session_id="s2", last_assistant_message="done")
    assert "tool.py:1" in reply["reason"]


def test_a_session_is_judged_only_on_its_own_lines_in_a_shared_file(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _fire(monkeypatch, "session-start", repo, session_id="s2")
    _write(monkeypatch, repo, "app.py", "x = 1\n" + _lines(0, 6), "s2")
    (repo / "app.py").write_text("x = 1\nz = 0\n" + _lines(0, 6))
    _edit(monkeypatch, repo, "app.py", [" x = 1", "+z = 0", " y0 = 0"])
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message="done")
    assert "Not verified" in reply["reason"]
    reply = _fire(monkeypatch, "stop", repo, session_id="s2", last_assistant_message="done")
    assert reply["reason"].startswith("6 added lines have not been independently reviewed")


def test_a_rewrite_records_only_the_lines_its_patch_adds(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = "x = 1\ny0 = 0\ny1 = 1\n"
    (repo / "app.py").write_text(content)
    tool_input = {"file_path": str(repo / "app.py"), "content": content}
    patch = [{"lines": [" x = 1", "-y = 0", "+y0 = 0", "+  y1 = 1  "]}]
    response = {"type": "update", "structuredPatch": patch}
    _fire(monkeypatch, "edit", repo, tool_input=tool_input, tool_response=response)
    assert state.written(repo, "s1") == Counter({"app.py\0y0 = 0": 1, "app.py\0y1 = 1": 1})


def test_an_edit_outside_the_repository_is_ignored(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path_factory.mktemp("elsewhere") / "other.py"
    tool_input = {"file_path": str(outside), "content": "y = 2\n"}
    assert _fire(monkeypatch, "edit", repo, tool_input=tool_input) == {}
    assert state.written(repo, "s1") == Counter()


def test_an_edit_without_a_file_path_is_ignored(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _fire(monkeypatch, "edit", repo, tool_input={"content": "y = 2\n"}) == {}
    assert state.written(repo, "s1") == Counter()


def test_concurrent_edits_are_all_recorded(repo: Path) -> None:
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: state.record_written(repo, "s1", Counter({f"y{i}": 1})), range(8)))
    assert state.written(repo, "s1") == Counter({f"y{i}": 1 for i in range(8)})


def test_checks_and_style_judge_only_this_sessions_files(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = """review_threshold = 999
[[checks]]
name = "lint"
cmd = "sh -c 'echo $@; exit 1' sh {py}"
"""
    _configure(repo, check)
    _fire(monkeypatch, "session-start", repo)
    _fire(monkeypatch, "session-start", repo, session_id="s2")
    _write(monkeypatch, repo, "tool.py", "y = 2\n", "s2")
    _write(monkeypatch, repo, "app.py", "x = 1\ny = 2  # as requested by the user\n", "s2")
    (repo / "app.py").write_text("x = 1\nz = 0\ny = 2  # as requested by the user\n")
    _edit(monkeypatch, repo, "app.py", [" x = 1", "+z = 0", " y = 2  # as requested by the user"])
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)["reason"]
    assert reason == "Fix these before finishing:\n\n`lint` failed:\napp.py"


def test_a_session_answers_only_for_as_many_copies_as_it_wrote(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _fire(monkeypatch, "session-start", repo, session_id="s2")
    (repo / "app.py").write_text("x = 1\n" + "pass\n" * 7)
    _edit(monkeypatch, repo, "app.py", [" x = 1", "+pass"])
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message="done")["reason"]
    assert "Not verified" in reason
    tool_input = {"file_path": str(repo / "app.py")}
    response = {"structuredPatch": [{"lines": [" pass", "+pass", "+pass", "+pass"]}]}
    _fire(monkeypatch, "edit", repo, session_id="s2", tool_input=tool_input, tool_response=response)
    _fire(monkeypatch, "edit", repo, session_id="s2", tool_input=tool_input, tool_response=response)
    assert state.written(repo, "s2") == Counter({"app.py\0pass": 6})
    removal = {"structuredPatch": [{"lines": [" x = 1", "-pass"]}]}
    _fire(monkeypatch, "edit", repo, tool_input=tool_input, tool_response=removal)
    assert state.written(repo, "s1") == Counter()


def test_a_write_that_changes_nothing_records_nothing(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool_input = {"file_path": str(repo / "app.py"), "content": "x = 1\n"}
    response = {"type": "update", "structuredPatch": []}
    _fire(monkeypatch, "edit", repo, tool_input=tool_input, tool_response=response)
    assert state.written(repo, "s1") == Counter()


def test_files_with_non_ascii_names_are_gated(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "café.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "café"], cwd=repo, check=True)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "café.py", "x = 1\n" + _lines(0, 10))
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message="done")["reason"]
    assert reason.startswith("10 added lines have not been independently reviewed (café.py)")


GITHUB_TOKEN = "ghp_" + "a1" * 18
MISSING_LINT = 'checks = [{ name = "lint", cmd = "no-such-tool-xyz {py}" }]\nreview_threshold = 5\n'


def test_secret_in_a_doc_blocks_without_running_checks(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = 'checks = [{ name = "boom", cmd = "false" }]\nreview_threshold = 5\n'
    _configure(repo, config)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "notes.md", f"token: {GITHUB_TOKEN}\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert reply["decision"] == "block"
    assert "notes.md:1: possible GitHub token" in reply["reason"]
    assert GITHUB_TOKEN not in reply["reason"] and "boom" not in reply["reason"]


def test_secret_already_present_at_start_is_not_flagged(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / ".env.example").write_text(f"TOKEN={GITHUB_TOKEN}\n")
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "b.py", "x = 2\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}


def test_session_suppression_blocks_the_stop(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / "tests").mkdir()
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "tests/test_x.py", "@pytest.mark.skip\ndef test_a():\n    pass\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "tests/test_x.py:1: pytest.mark.skip needs a reason" in reply["reason"]


def test_missing_tool_blocks_until_named(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(repo, MISSING_LINT)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "b.py", "x = 2\ny = 3\n")
    first = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert first["decision"] == "block" and "`lint`" in first["reason"]
    linting = "Ran pytest.\nNot verified: linting"
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=linting)["decision"] == "block"
    named = "Ran pytest.\nNot verified: lint, not installed"
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=named)
    assert "decision" not in reply
    assert "lint – not installed" in reply["systemMessage"]
    _write(monkeypatch, repo, "b.py", "x = 2\ny = 3\nz = 4\n")
    again = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "`lint`" in again["reason"]


def test_missing_tool_keeps_checks_unrecorded(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(repo, MISSING_LINT)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "b.py", _lines(0, 10))
    first = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "diff-reviewer" in first["reason"]
    session = state.load_session(repo, "s1")
    assert session is not None and session.checked == ""
    _report(monkeypatch, repo)
    second = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "`lint`" in second["reason"]


def test_review_request_names_every_unreviewed_file_in_order(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "b.py", _lines(0, 3))
    _write(monkeypatch, repo, "a.py", _lines(0, 4))
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message="done")["reason"]
    assert reason.startswith(
        f"{3 + 4} added lines have not been independently reviewed (a.py, b.py)."
    )


def test_the_notice_marks_each_check_that_ran(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A check whose files did not change is left out; one that is not installed is named."""
    checks = """review_threshold = 999
[[checks]]
name = "ok"
cmd = "true"
[[checks]]
name = "lint"
cmd = "no-such-tool-xyz {py}"
[[checks]]
name = "vet"
cmd = "false"
suffixes = [".go"]
"""
    _configure(repo, checks)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "b.py", "x = 2\n")
    named = "Ran pytest.\nNot verified: lint, not installed"
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=named)
    assert reply.keys() == {"systemMessage"}
    assert re.fullmatch(r"devgate: ok ✓ · lint – not installed \(\d+s\)", reply["systemMessage"])


def test_a_disabled_gate_lets_a_violating_change_stop(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(repo, "checks = []\nreview_threshold = 5\nenabled = false\n")
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "b.py", "x = 1  # as requested by the user\n" + _lines(0, 10))
    assert _fire(monkeypatch, "stop", repo, last_assistant_message="done") == {}


def test_the_launcher_runs_a_hook_from_its_own_path(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "b.py", _lines(0, 10))
    event = {"session_id": "s1", "cwd": str(repo), "last_assistant_message": "done"}
    run = subprocess.run(
        [sys.executable, "-I", str(LAUNCHER), "stop"],
        cwd=repo,
        input=json.dumps(event),
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0
    reply = json.loads(run.stdout)
    assert reply["decision"] == "block"
    assert reply["reason"].startswith("10 added lines have not been independently reviewed (b.py).")


def test_check_output_never_echoes_a_secret(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = 'checks = [{ name = "echo", cmd = "sh -c \'cat \\"$@\\"; exit 1\' sh {py}" }]\n'
    _configure(repo, config + "review_threshold = 5\n")
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "b.py", f'TOKEN = "{GITHUB_TOKEN}"\n')
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)["reason"]
    assert "`echo` failed:\n(line not shown: it holds a possible secret)" in reason
    assert GITHUB_TOKEN not in reason


def _package(repo: Path, name: str, modules: int) -> None:
    """Commit a package holding `modules` code files besides its `__init__.py` and tests."""
    (repo / name / "tests").mkdir(parents=True)
    for path in ["__init__.py", "tests/test_m0.py", *(f"m{i}.py" for i in range(modules))]:
        (repo / name / path).write_text("x = 1\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "pkg"], cwd=repo, check=True)


def test_a_module_that_crowds_its_package_blocks(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(repo, "checks = []\nreview_threshold = 999\nmax_modules = 3\n")
    _package(repo, "pkg", 3)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "pkg/tests/test_m1.py", "x = 2\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}
    _write(monkeypatch, repo, "pkg/m3.py", "x = 2\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "pkg/m3.py:1: pkg/ now holds 4 modules (limit 3)" in reply["reason"]


def test_files_git_ignores_do_not_count_toward_a_package(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = "checks = []\nreview_threshold = 999\nmax_modules = 3\n"
    _configure(repo, config)
    (repo / ".gitignore").write_text("pkg/_version.py\n")
    _package(repo, "pkg", 2)
    (repo / "pkg/_version.py").write_text("v = 1\n")
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "pkg/m2.py", "x = 2\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}


def test_a_module_deleted_in_the_same_change_frees_its_place(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = "checks = []\nreview_threshold = 999\nmax_modules = 3\n"
    _configure(repo, config)
    _package(repo, "pkg", 3)
    _fire(monkeypatch, "session-start", repo)
    (repo / "pkg/m0.py").unlink()
    _write(monkeypatch, repo, "pkg/m3.py", "x = 2\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}


def test_modules_at_the_repository_root_form_a_package(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = "checks = []\nreview_threshold = 999\nmax_modules = 2\n"
    _configure(repo, config)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "cli.py", "x = 2\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}
    _write(monkeypatch, repo, "tool.py", "x = 3\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "cli.py:1: ./ now holds 3 modules (limit 2)" in reply["reason"]


def test_an_already_crowded_package_blocks(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(repo, "checks = []\nreview_threshold = 999\nmax_modules = 3\n")
    _package(repo, "pkg", 5)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "pkg/m5.py", "x = 2\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "pkg/m5.py:1: pkg/ now holds 6 modules (limit 3)" in reply["reason"]
    assert "crowded packages" not in json.dumps(reply)


def test_a_grown_package_blocks_again_on_a_later_turn(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(repo, "checks = []\nreview_threshold = 999\nmax_modules = 3\n")
    _package(repo, "pkg", 5)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "pkg/m5.py", "x = 2\n")
    _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    _write(monkeypatch, repo, "y.py", "y = 1\n")
    again = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "pkg/ now holds 6 modules" in again["reason"]


def test_an_adopted_session_records_module_counts(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _package(repo, "pkg", 2)
    _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    session = state.load_session(repo, "s1")
    assert session is not None and session.modules == {"pkg": 2, "": 1}


def test_a_module_written_by_the_shell_crowds_its_package(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(repo, "checks = []\nreview_threshold = 999\nmax_modules = 3\n")
    _package(repo, "pkg", 3)
    _fire(monkeypatch, "session-start", repo)
    (repo / "pkg/m3.py").write_text("x = 2\n")
    _write(monkeypatch, repo, "x.py", "x = 1\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "pkg/m3.py:1: pkg/ now holds 4 modules (limit 3)" in reply["reason"]


def test_untracked_module_at_session_start_does_not_count(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(repo, "checks = []\nreview_threshold = 999\nmax_modules = 3\n")
    _package(repo, "pkg", 2)
    (repo / "pkg/m2.py").write_text("x = 2\n")
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "pkg/m3.py", "x = 3\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert "pkg/m3.py:1: pkg/ now holds 4 modules (limit 3)" in reply["reason"]


def test_renaming_in_a_crowded_package_passes(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(repo, "checks = []\nreview_threshold = 999\nmax_modules = 3\n")
    _package(repo, "pkg", 5)
    _fire(monkeypatch, "session-start", repo)
    subprocess.run(["git", "mv", "pkg/m0.py", "pkg/n0.py"], cwd=repo, check=True)
    _write(monkeypatch, repo, "x.py", "x = 1\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}


def test_shell_written_lines_are_not_judged_for_wording(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(repo, "checks = []\nreview_threshold = 999\n")
    _fire(monkeypatch, "session-start", repo)
    (repo / "pkg2").mkdir()
    (repo / "pkg2/b.py").write_text("y = 2  # as requested by the user\n")
    _write(monkeypatch, repo, "a.py", "x = 1\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}


def test_session_start_records_module_counts(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _package(repo, "pkg", 2)
    _fire(monkeypatch, "session-start", repo)
    session = state.load_session(repo, "s1")
    assert session is not None and session.modules == {"pkg": 2, "": 1}


def _tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **scripts: str) -> None:
    """Put fake tools, each a shell script body, first on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool, body in scripts.items():
        executable(bin_dir / tool, body)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")


def test_python_checks_skip_after_a_ts_edit(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tools(tmp_path_factory.mktemp("t"), monkeypatch, pytest="echo boom; exit 1")
    _configure(repo, "review_threshold = 999\n")
    (repo / "pyproject.toml").write_text("[tool.pytest.ini_options]\n")
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "a.ts", "export const x = 1;\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}


def test_go_failure_blocks_the_stop(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    vet = 'if [ "$1" = vet ]; then echo "./a.go:1:1: bad"; exit 1; fi'
    _tools(tmp_path_factory.mktemp("t"), monkeypatch, go=vet, gofmt="exit 0")
    _configure(repo, "review_threshold = 999\n")
    (repo / "go.mod").write_text("module x\n")
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "a.go", "package x\n")
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)["reason"]
    assert "`go-vet` failed:\n./a.go:1:1: bad" in reason


def test_settings_files_check_runs_after_its_edit(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = """review_threshold = 999
[[checks]]
name = "lint"
cmd = "sh -c 'echo $@; exit 1' sh {files}"
suffixes = [".ts"]
"""
    _configure(repo, check)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "a.ts", "export const x = 1;\n")
    _write(monkeypatch, repo, "b.py", "y = 2\n")
    reason = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)["reason"]
    assert reason == "Fix these before finishing:\n\n`lint` failed:\na.ts"


def test_missing_script_tool_is_named_not_blocked(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = "echo 'sh: eslint: command not found' >&2; exit 127"
    _tools(tmp_path_factory.mktemp("t"), monkeypatch, **{"fake-npm": missing})
    check = 'review_threshold = 999\n[[checks]]\nname = "lint"\ncmd = "fake-npm run lint"\n'
    _configure(repo, check)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "a.ts", "export const x = 1;\n")
    first = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert first["decision"] == "block" and "not installed: `lint`" in first["reason"]
    named = "Ran pytest.\nNot verified: lint, eslint is not installed"
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=named)
    assert "decision" not in reply and "lint – not installed" in reply["systemMessage"]


def test_a_stop_with_nothing_to_judge_resets_the_block_count(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fire(monkeypatch, "session-start", repo)
    started = state.load_session(repo, "s1")
    assert started is not None
    state.save_session(repo, "s1", dataclasses.replace(started, blocks=2))
    assert _fire(monkeypatch, "stop", repo, last_assistant_message="chat") == {}
    saved = state.load_session(repo, "s1")
    assert saved is not None
    assert (saved.blocks, saved.passed) == (0, snapshot(repo).fingerprint)


def _counted_check(repo: Path, marker: Path) -> None:
    """Configure a passing check that appends a line to `marker` each time it runs."""
    check = f"""review_threshold = 999
[[checks]]
name = "count"
cmd = "sh -c 'echo ran >> {marker}'"
"""
    _configure(repo, check)


def test_a_passed_check_does_not_run_again(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "runs"
    _counted_check(repo, marker)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "a.py", "x = 2\n")
    _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert marker.read_text().splitlines() == ["ran"]


def test_a_doc_edit_does_not_rerun_a_passed_check(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "runs"
    _counted_check(repo, marker)
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "a.py", "x = 2\n")
    _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    _write(monkeypatch, repo, "notes.md", "a note\n")
    _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert marker.read_text().splitlines() == ["ran"]


def test_a_session_file_without_modules_is_judged(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = {"baseline": {}, "passed": "", "checked": "", "blocks": 0}
    (state.directory(repo) / "session-s1.json").write_text(json.dumps(old))
    _write(monkeypatch, repo, "a.py", "x = 1  # as requested by the user\n")
    reply = _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)
    assert reply["decision"] == "block" and "a.py:1" in reply["reason"]


def test_the_saved_session_keeps_its_keys(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "a.py", "x = 1  # as requested by the user\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT)["decision"]
    saved = json.loads((repo / ".git/devgate/session-s1.json").read_text())
    assert saved.keys() == {"baseline", "passed", "checked", "blocks", "modules"}


def test_bad_suffixes_fail_open(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure(repo, '[[checks]]\nname = "l"\ncmd = "false"\nsuffixes = ".ts"\n')
    _fire(monkeypatch, "session-start", repo)
    _write(monkeypatch, repo, "a.ts", "export const x = 1;\n")
    assert _fire(monkeypatch, "stop", repo, last_assistant_message=PASSING_REPORT) == {}
    assert "ValueError" in capsys.readouterr().err
