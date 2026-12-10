"""Unit tests for which tool calls ask, and why."""

import pytest

from askfirst.rules import reasons

from .commands import (
    DELETE_COMMANDS,
    DELETES,
    FORGE,
    FORGE_READS,
    FORGE_WRITES,
    GIT,
    GIT_ALWAYS,
    GIT_CONDITIONAL,
    GIT_READS,
    SECRET,
    labels,
)


def _bash(command: str) -> tuple[str, ...]:
    return reasons("Bash", {"command": command})


@pytest.mark.parametrize("command", DELETE_COMMANDS)
def test_deletion_commands_ask(command: str) -> None:
    assert _bash(command) == (f"{DELETES}: {command}",)


def test_find_delete_asks() -> None:
    assert labels(_bash("find . -name '*.pyc' -delete")) == {DELETES}


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("find . -exec rm {} \\;", (f"{DELETES}: rm {{}}",)),
        ("find . -execdir rm {} +", (f"{DELETES}: rm {{}}",)),
        ("find . -delete", (f"{DELETES}: find . -delete",)),
        ("find . -exec rm {}", (f"{DELETES}: rm {{}}",)),
    ],
)
def test_find_exec_rm_asks(command: str, expected: tuple[str, ...]) -> None:
    assert _bash(command) == expected


@pytest.mark.parametrize("command", ["find . -exec grep -l x {} \\;", "find . -name '*.py'"])
def test_find_exec_harmless_passes(command: str) -> None:
    assert _bash(command) == ()


@pytest.mark.parametrize("args", GIT_ALWAYS)
def test_git_writes_ask(args: str) -> None:
    assert labels(_bash(f"git {args}")) == {GIT}


@pytest.mark.parametrize("command", GIT_CONDITIONAL)
def test_git_conditional_writes_ask(command: str) -> None:
    assert labels(_bash(command)) == {GIT}


@pytest.mark.parametrize(
    "command",
    [
        "git -C repo push",
        "git -c core.x=y commit",
        "git --git-dir=.git reset --hard",
        "git --git-dir .git reset",
        "git --no-pager rebase main",
    ],
)
def test_git_global_options_are_skipped(command: str) -> None:
    assert labels(_bash(command)) == {GIT}


@pytest.mark.parametrize("command", GIT_READS)
def test_git_reads_pass(command: str) -> None:
    assert _bash(command) == ()


@pytest.mark.parametrize("command", FORGE_WRITES)
def test_forge_writes_ask(command: str) -> None:
    assert labels(_bash(command)) == {FORGE}


@pytest.mark.parametrize("command", FORGE_READS)
def test_forge_reads_pass(command: str) -> None:
    assert _bash(command) == ()


@pytest.mark.parametrize("command", ["[[ -f x ]] && (( n > 1 ))", "[[ -f .env ]]"])
def test_shell_tests_and_arithmetic_pass(command: str) -> None:
    assert _bash(command) == ()


@pytest.mark.parametrize(
    ("command", "label"),
    [
        ('bash -c "rm x"', DELETES),
        ("sh -lc 'git push'", GIT),
        ('eval "rm x"', DELETES),
        ("echo $(rm x)", DELETES),
        ("echo `git push`", GIT),
        ('echo "$(echo $(rm x))"', DELETES),
        ("cat <(rm x)", DELETES),
        ("bash -o pipefail -ec 'rm x'", DELETES),
    ],
)
def test_nested_shells_are_checked(command: str, label: str) -> None:
    assert labels(_bash(command)) == {label}


@pytest.mark.parametrize("command", ["diff <(git stash show) y", "echo $((2*3))"])
def test_nested_reads_pass(command: str) -> None:
    assert _bash(command) == ()


@pytest.mark.parametrize(
    "command",
    ["python3 - <<'EOF'\nrm -rf /\nEOF", "python3 - <<'EOF'\nprint('it's rm -rf /')\nEOF"],
)
def test_heredoc_body_is_data(command: str) -> None:
    assert _bash(command) == ()


def test_tab_stripped_heredoc_ends_at_indented_delimiter() -> None:
    assert _bash("cat <<-END\n\trm x\n\tEND\nrm y") == (f"{DELETES}: rm y",)


def test_commit_heredoc_idiom_is_one_git_reason() -> None:
    found = _bash("git commit -m \"$(cat <<'EOF'\nfix: it's done\nEOF\n)\"")
    assert len(found) == 1 and found[0].startswith(f"{GIT}: git commit -m ")


@pytest.mark.parametrize(
    "command",
    [
        "echo $((1<<3)); rm x",
        'grep "<<EOF" f && rm x',
        "cat <<<foo\nrm x",
        "echo '<<EOF'\nrm x\nEOF",
        "echo \\' <<EOF\nrm y\nEOF\nrm x",
    ],
)
def test_false_heredocs_hide_nothing(command: str) -> None:
    assert _bash(command) == (f"{DELETES}: rm x",)


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Read", {"file_path": "/r/.env"}),
        ("Write", {"file_path": "k.pem"}),
        ("Edit", {"file_path": "id_rsa"}),
        ("MultiEdit", {"file_path": ".netrc"}),
        ("Grep", {"path": ".env.local", "pattern": "x"}),
        ("Grep", {"glob": "*.pem", "pattern": "x"}),
    ],
)
def test_file_tools_on_secrets_ask(tool: str, tool_input: dict[str, str]) -> None:
    found = reasons(tool, tool_input)
    assert len(found) == 1 and found[0].startswith(f"{SECRET}: ")


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Grep", {"glob": "*.py", "pattern": "x"}),
        ("Read", {"file_path": "/r/.env.example"}),
        ("Grep", {"pattern": "x"}),
        ("Glob", {"pattern": ".env*"}),
    ],
)
def test_file_tools_elsewhere_pass(tool: str, tool_input: dict[str, str]) -> None:
    assert reasons(tool, tool_input) == ()


@pytest.mark.parametrize(
    ("command", "shown"),
    [
        ("cat .env", ".env"),
        ("cp .env /tmp/x", ".env"),
        ("echo x > .env", ".env"),
        ("echo x>.env", ".env"),
        ("cat <.env", ".env"),
        ("cp .env* b/", ".env*"),
        ("uv run --env-file=.env app", ".env"),
        ('bash -c "cat ~/.netrc"', "~/.netrc"),
    ],
)
def test_bash_naming_a_secret_asks(command: str, shown: str) -> None:
    assert _bash(command) == (f"{SECRET}: {shown}",)


@pytest.mark.parametrize("command", ["command -v rm", "xargs", "env"])
def test_command_that_runs_nothing_passes(command: str) -> None:
    assert _bash(command) == ()


def test_redirection_alone_is_checked() -> None:
    assert _bash("> .env") == (f"{SECRET}: .env",)


def test_bash_naming_a_template_passes() -> None:
    assert _bash("cat .env.example") == ()


def test_reasons_are_ordered_and_distinct() -> None:
    assert _bash("rm a && git push && rm a && cat .env") == (
        f"{DELETES}: rm a",
        f"{GIT}: git push",
        f"{SECRET}: .env",
    )


def test_long_command_is_cut() -> None:
    command = "rm " + " ".join(f"file{n}" for n in range(100))
    (reason,) = _bash(command)
    shown = reason.removeprefix(f"{DELETES}: ")
    assert shown == command[:80] + "…"


def test_unwrapped_command_is_shown() -> None:
    assert _bash("sudo /bin/rm x") == (f"{DELETES}: /bin/rm x",)


def test_bash_command_that_is_not_a_string_is_an_error() -> None:
    with pytest.raises(TypeError):
        reasons("Bash", {"command": ["rm", "x"]})
