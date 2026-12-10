"""Unit tests for finding every simple command a Bash text would run."""

import pytest

from askfirst.shell import simple_commands


def test_commands_found_in_compound_text() -> None:
    text = "cd a && rm b; echo c | xargs d || (git push) & { ls; }\nwc"
    assert simple_commands(text) == (
        ("cd", "a"),
        ("rm", "b"),
        ("echo", "c"),
        ("d",),
        ("git", "push"),
        ("ls",),
        ("wc",),
    )


@pytest.mark.parametrize(
    ("text", "command"),
    [
        ('for f in a b; do rm "$f"; done', ("rm", "$f")),
        ("if true; then git push; fi", ("git", "push")),
    ],
)
def test_shell_keywords_are_dropped(text: str, command: tuple[str, ...]) -> None:
    assert command in simple_commands(text)


@pytest.mark.parametrize("text", ["case x in a) rm y ;; esac", "f() { rm y; }"])
def test_case_and_function_bodies_are_found(text: str) -> None:
    assert ("rm", "y") in simple_commands(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (">&2 rm x", (("rm", "x"),)),
        ("make 2>&1 | tee log", (("make",), ("tee", "log"))),
        ("rm x 2>/dev/null", (("rm", "x"),)),
        ("echo 2 > f", (("echo", "2"),)),
    ],
)
def test_redirections_are_not_argv(text: str, expected: tuple[tuple[str, ...], ...]) -> None:
    assert simple_commands(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "/bin/rm x",
        "\\rm x",
        "A=1 B=2 rm x",
        "env -i PATH=/bin rm x",
        "command rm x",
        "nohup rm x",
        "time rm x",
        "nice -n 5 rm x",
        "timeout -s KILL 10 rm x",
        "sudo -u u rm x",
        "xargs -n1 -I{} rm {}",
        "rtk git push",
        "rtk proxy git push",
        "exec env rm x",
        "env -u HOME rm x",
        'env -S "rm x"',
        "command -p rm x",
        "nice -5 rm x",
        "exec -a n rm x",
        "sudo -- rm x",
        "env --unset=HOME rm x",
        "bash -c -- 'rm x'",
    ],
)
def test_wrappers_are_unwrapped(text: str) -> None:
    executables = {argv[0].rsplit("/", 1)[-1] for argv in simple_commands(text)}
    assert executables & {"rm", "git"}


@pytest.mark.parametrize("text", ["command -v rm", "xargs"])
def test_wrapper_that_runs_nothing_yields_no_command(text: str) -> None:
    assert simple_commands(text) == ()


def test_comment_runs_nothing() -> None:
    assert simple_commands("git status # rm x") == (("git", "status"),)


def test_quoted_newline_stays_in_its_word() -> None:
    assert simple_commands('git commit -m "a\nb"') == (("git", "commit", "-m", "a\nb"),)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('echo "a\\"b" && rm x', (("echo", 'a"b'), ("rm", "x"))),
        ('echo "a\\\nb"', (("echo", "ab"),)),
        ("git status \\\n&& rm x", (("git", "status"), ("rm", "x"))),
    ],
)
def test_escapes_and_continuations(text: str, expected: tuple[tuple[str, ...], ...]) -> None:
    assert simple_commands(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("echo '$(rm x)'", (("echo", "$(rm x)"),)),
        ("echo '`rm x`'", (("echo", "`rm x`"),)),
        ("echo '<(rm x)'", (("echo", "<(rm x)"),)),
        (
            "grep -o '`t_[a-z]*`' f.md | tr -d '`'",
            (("grep", "-o", "`t_[a-z]*`", "f.md"), ("tr", "-d", "`")),
        ),
        ('grep "a<(b" f', (("grep", "a<(b", "f"),)),
        (
            "sed -n \"$(grep -n 'f(' a | cut -d: -f1),+5p\" a",
            (
                ("grep", "-n", "f(", "a"),
                ("cut", "-d:", "-f1"),
                ("sed", "-n", "$(grep -n 'f(' a | cut -d: -f1),+5p", "a"),
            ),
        ),
        ("echo $(grep -c 'a)' f)", (("grep", "-c", "a)", "f"), ("echo", "$(grep -c 'a)' f)"))),
    ],
)
def test_quoted_substitution_characters_are_literal(
    text: str, expected: tuple[tuple[str, ...], ...]
) -> None:
    assert simple_commands(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        'echo "it\'s $(rm x)"',
        "echo \\'`rm x`\\'",
        'echo $(echo "(" && rm x)',
        "git status # it's\necho `rm x`",
        "echo $'\\'' $(rm x) \\'",
        "echo \"$(echo ')' && rm x)\"",
        "echo $((echo ')' ; echo) ; rm x)",
        "echo $((echo a) ; rm x)",
        "echo $$'\\' `rm x` 'a'",
    ],
)
def test_a_quote_bash_does_not_see_hides_no_substitution(text: str) -> None:
    assert ("rm", "x") in simple_commands(text)


def test_empty_text_has_no_commands() -> None:
    assert simple_commands("   \n ") == ()


@pytest.mark.parametrize(
    "text", ['echo "unterminated', "echo 'open", "echo $(rm x", "echo `rm x", "cat >"]
)
def test_unlexable_text_raises(text: str) -> None:
    with pytest.raises(ValueError):
        simple_commands(text)
