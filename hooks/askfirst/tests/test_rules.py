"""Unit tests for which tool calls ask, and why."""

import pytest

from askfirst.rules import reasons

DELETES = "deletes files"
GIT = "changes git state"
FORGE = "writes to GitHub or GitLab"
SECRET = "touches a likely secret file"

GIT_ALWAYS = (
    "am p.patch",
    "apply p.diff",
    "checkout -b x",
    "cherry-pick abc",
    "clean -fd",
    "commit -m x",
    "filter-branch x",
    "filter-repo x",
    "gc",
    "merge main",
    "mv a b",
    "prune",
    "pull",
    "push origin main",
    "rebase main",
    "reset --hard",
    "restore f",
    "revert abc",
    "rm f",
    "submodule update",
    "switch main",
    "symbolic-ref HEAD refs/heads/x",
    "update-ref refs/heads/x abc",
)
GIT_CONDITIONAL = (
    "git add -A",
    "git add f",
    "git add -N -u",
    "git add -N -p",
    "git add -Nf x",
    "git add -- -N",
    "git branch -D x",
    "git branch -df x",
    "git branch -C a b",
    "git stash",
    "git stash pop",
    "git tag v1",
    "git config user.name X",
    "git config --unset a.b",
    "git reflog expire --all",
    "git remote set-url origin u",
    "git remote rm o",
    "git worktree remove w",
    "git worktree add -B b w",
    "git worktree prune",
    "git config --unset-all a.b",
    "git config -e",
    "git config set a.b c",
    "git tag -a v1 -m x",
    "git tag -d v1",
    "git tag --sort=v:refname v2",
    "git tag --format=x v3",
    "git tag --sort v:refname",
    "git tag --column v11",
    "git tag -i v9",
    "git tag --omit-empty v10",
    "git stash -u",
    "git stash -m x",
    "git stash push",
)
GIT_READS = (
    "git status",
    "git diff",
    "git log",
    "git show",
    "git fetch",
    "git grep x",
    "git blame f",
    "git ls-files",
    "git rev-parse HEAD",
    "git branch",
    "git branch -a",
    "git stash list",
    "git tag",
    "git tag -l",
    "git config --get user.name",
    "git remote -v",
    "git worktree list",
    "git config --list",
    "git config get user.name",
    "git config user.name",
    "git config -f f --get a.b",
    "git tag -l 'v*'",
    "git tag -n",
    "git tag -n5",
    "git tag --contains x",
    "git tag --sort=-v:refname",
    "git tag --format=%(refname)",
    "git tag --sort=v:refname --column",
    "git tag -i",
    "git tag --ignore-case",
    "git tag --color=never",
    "git tag --no-color",
    "git tag --no-column",
    "git tag --omit-empty",
    "git -C repo status",
    "git stash show -p",
    "git",
    "git --version",
    "git add -N f",
    "git -C repo add -N f",
    "git add --intent-to-add a b",
    "git add f -N",
    "git add -N -- -f",
)
FORGE_WRITES = (
    "gh pr create",
    "gh pr merge 3",
    "gh pr checkout 3",
    "gh issue comment 1 -b x",
    "gh repo delete x",
    "gh api repos/o/r/issues -f title=x",
    "gh api -X POST x",
    "gh api --method delete x",
    "gh api -XPOST x",
    "gh api x --method=POST",
    "gh api x -ftitle=x",
    "gh api x --field=a=b",
    "glab mr create",
    "glab mr approve 1",
)
FORGE_READS = (
    "gh pr view 3",
    "gh pr list",
    "gh pr checks",
    "gh run watch 9",
    "gh auth status",
    "gh search prs x",
    "gh api repos/o/r",
    "gh api -X GET x",
    "gh api x --method=get",
    "glab mr view 1",
    "glab ci trace",
)


def _bash(command: str) -> tuple[str, ...]:
    return reasons("Bash", {"command": command})


def _labels(command: str) -> set[str]:
    return {reason.split(": ", 1)[0] for reason in _bash(command)}


@pytest.mark.parametrize(
    "command", ["rm a", "rm -rf build", "rmdir d", "unlink f", "shred -u f", "trash x"]
)
def test_deletion_commands_ask(command: str) -> None:
    assert _bash(command) == (f"{DELETES}: {command}",)


def test_find_delete_asks() -> None:
    assert _labels("find . -name '*.pyc' -delete") == {DELETES}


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
    assert _labels(f"git {args}") == {GIT}


@pytest.mark.parametrize("command", GIT_CONDITIONAL)
def test_git_conditional_writes_ask(command: str) -> None:
    assert _labels(command) == {GIT}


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
    assert _labels(command) == {GIT}


@pytest.mark.parametrize("command", GIT_READS)
def test_git_reads_pass(command: str) -> None:
    assert _bash(command) == ()


@pytest.mark.parametrize("command", FORGE_WRITES)
def test_forge_writes_ask(command: str) -> None:
    assert _labels(command) == {FORGE}


@pytest.mark.parametrize("command", FORGE_READS)
def test_forge_reads_pass(command: str) -> None:
    assert _bash(command) == ()


def test_shell_tests_and_arithmetic_pass() -> None:
    assert _bash("[[ -f x ]] && (( n > 1 ))") == ()
    assert _bash("[[ -f .env ]]") == ()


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
    assert _labels(command) == {label}


@pytest.mark.parametrize("command", ["diff <(git stash show) y", "echo $((2*3))"])
def test_nested_reads_pass(command: str) -> None:
    assert _bash(command) == ()


def test_heredoc_body_is_data() -> None:
    assert _bash("python3 - <<'EOF'\nprint(\"it's rm -rf /\")\nEOF") == ()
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
