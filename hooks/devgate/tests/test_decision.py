"""Unit tests: the stop decision and the session update, on values alone."""

from collections import Counter
from dataclasses import FrozenInstanceError

import pytest
from devgate_builders import file_diff

from devgate import gate
from devgate.checks import Result
from devgate.config import Config
from devgate.diff import FileDiff, Snapshot, line_key
from devgate.state import Session

PASSING_REPORT = "Ran pytest.\nNot verified: nothing"
FAILED_LINT = Result("lint", False, 0.0, "a.py:1: bad")


def _written(*files: FileDiff) -> Counter[str]:
    return Counter(line_key(file.path, text) for file in files for _, text in file.added)


def _scope(*files: FileDiff, config: Config) -> gate.Scope:
    """The scope of a session that wrote every added line of these files."""
    scope = gate.scope(Snapshot(files, "snap"), Session(), _written(*files), config)
    assert scope is not None
    return scope


def test_evaluate_blocks_on_a_failed_check() -> None:
    config = Config()
    scope = _scope(file_diff("a.py", "x = 1"), config=config)
    facts = gate.Facts(results=(FAILED_LINT,))
    decision = gate.evaluate(scope, facts, Session(), config, PASSING_REPORT, False)
    assert decision.reason.startswith("Fix these before finishing:")
    assert "`lint` failed" in decision.reason


GROWN_LENGTH = 6  # 4 lines before the change, already over max_lines


def _grown(*results: Result) -> gate.Decision:
    """Judge a change that grows `a.py` by 2 lines past `max_lines = 3`, with these results."""
    config = Config(max_lines=3, size_growth=1)
    scope = _scope(file_diff("a.py", "y0 = 0", "y1 = 1"), config=config)
    facts = gate.Facts(results=results, lengths={"a.py": GROWN_LENGTH})
    return gate.evaluate(scope, facts, Session(), config, PASSING_REPORT, False)


def test_evaluate_lists_grown_files_for_the_backlog() -> None:
    decision = _grown()
    assert decision.reason == ""
    assert decision.oversized == {"a.py": GROWN_LENGTH}


def test_evaluate_leaves_the_backlog_alone_while_blocking() -> None:
    decision = _grown(FAILED_LINT)
    assert decision.reason.startswith("Fix these before finishing:")
    assert decision.oversized == {}


def test_scope_is_none_once_the_change_passed() -> None:
    file = file_diff("a.py", "x = 1")
    assert (
        gate.scope(Snapshot((file,), "snap"), Session(passed="snap"), _written(file), Config())
        is None
    )


def test_scope_is_none_when_the_session_wrote_nothing() -> None:
    snap = Snapshot((file_diff("a.py", "x = 1"),), "snap")
    assert gate.scope(snap, Session(), Counter(), Config()) is None


@pytest.mark.parametrize(("checked", "kept"), [("", "old"), ("new", "new")])
def test_settle_counts_a_block(checked: str, kept: str) -> None:
    session = Session(passed="p", checked="old", blocks=1)
    decision = gate.Decision(reason="r", checked=checked)
    settled, reply = gate.settle(session, decision, "snap", 3)
    assert settled == Session(passed="p", checked=kept, blocks=2)
    assert reply == {"decision": "block", "reason": "r"}


def test_settle_gives_up_after_the_limit() -> None:
    settled, reply = gate.settle(Session(blocks=3), gate.Decision(reason="r"), "snap", 3)
    assert reply == {"systemMessage": "devgate: gave up after 3 attempts; still open:\nr"}
    assert (settled.blocks, settled.passed) == (0, "snap")


def test_settle_keeps_the_session_unsettled_while_a_review_runs() -> None:
    session = Session(passed="old", blocks=1)
    decision = gate.Decision(notice="n", settled=False)
    settled, reply = gate.settle(session, decision, "snap", 3)
    assert settled.passed == "old"
    assert reply == {"systemMessage": "n"}


def test_session_is_frozen() -> None:
    session = Session()
    with pytest.raises(FrozenInstanceError):
        session.blocks = 1  # pyright: ignore[reportAttributeAccessIssue] - the assignment is the test
