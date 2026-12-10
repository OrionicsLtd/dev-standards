"""Unit tests for the user's allowed secret files and the guard on their settings file."""

from typing import Any

import pytest

from askfirst.allow import Allowance, parse
from askfirst.rules import reasons

SECRET = "touches a likely secret file"
SETTINGS = "touches the dev-standards settings"
DELETES = "deletes files"

ALLOWED = frozenset({"/r/.env", "/r/sub/.env.local", "/h/a/.env"})
IN_REPO = Allowance(ALLOWED, home="/h", cwd="/r")
ELSEWHERE = Allowance(ALLOWED, home="/h", cwd="/x")
NO_CWD = Allowance(ALLOWED, home="/h")


def _labels(found: tuple[str, ...]) -> set[str]:
    return {reason.split(": ", 1)[0] for reason in found}


def test_settings_parse() -> None:
    text = (
        '["~/r".askfirst]\nallowed_secrets = [".env", "a/../b/.env.local"]\n'
        '["/abs".askfirst]\nallowed_secrets = ["x.pem"]\n'
        '["/d".devgate]\nenabled = false\n'
    )
    assert parse(text, "/h") == {"/h/r/.env", "/h/r/b/.env.local", "/abs/x.pem"}


@pytest.mark.parametrize(
    "text", ["", '["/d".devgate]\nenabled = false\n', '["rel".devgate]\nenabled = false\n']
)
def test_settings_without_askfirst_allow_nothing(text: str) -> None:
    assert parse(text, "/h") == frozenset()


@pytest.mark.parametrize(
    "text",
    [
        '["/r".askfirst',
        "enabled = false\n",
        '["/r"]\naskfirst = 1\n',
        '["/r".askfirst]\nother = 1\n',
        '["rel".askfirst]\nallowed_secrets = [".env"]\n',
        '["~/r".askfirst]\nallowed_secrets = ["/x/.env"]\n',
        '["~/r".askfirst]\nallowed_secrets = ["~/.env"]\n',
        '["~/r".askfirst]\nallowed_secrets = [""]\n',
        '["~/r".askfirst]\nallowed_secrets = ".env"\n',
        '["~/r".askfirst]\nallowed_secrets = [1]\n',
    ],
)
def test_bad_settings_are_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        parse(text, "/h")


@pytest.mark.parametrize(
    ("allowance", "tool", "tool_input"),
    [
        (IN_REPO, "Bash", {"command": "cat .env"}),
        (IN_REPO, "Bash", {"command": "cat /r/.env"}),
        (IN_REPO, "Bash", {"command": "cat sub/../.env"}),
        (IN_REPO, "Bash", {"command": "ENV_FILE=/r/.env python x.py"}),
        (IN_REPO, "Bash", {"command": "ENV_FILE=~/a/.env python x.py"}),
        (IN_REPO, "Bash", {"command": "uv run --env-file=.env app"}),
        (IN_REPO, "Bash", {"command": 'bash -c "cat sub/.env.local"'}),
        (IN_REPO, "Read", {"file_path": "/r/.env"}),
        (IN_REPO, "Read", {"file_path": ".env"}),
        (IN_REPO, "Edit", {"file_path": "sub/.env.local"}),
        (IN_REPO, "Grep", {"path": "/r/sub/.env.local", "pattern": "x"}),
        (ELSEWHERE, "Bash", {"command": "cd /r && grep K .env"}),
        (ELSEWHERE, "Bash", {"command": "cd ~/a; cat .env"}),
        (ELSEWHERE, "Bash", {"command": "cd /r\ncat sub/.env.local"}),
    ],
)
def test_allowed_secret_passes(allowance: Allowance, tool: str, tool_input: dict[str, Any]) -> None:
    assert reasons(tool, tool_input, allowance) == ()


@pytest.mark.parametrize(
    ("allowance", "tool", "tool_input"),
    [
        *(
            (IN_REPO, "Bash", {"command": command})
            for command in (
                "cat .env.local",
                "cat sub/.env",
                "cat .ENV",
                "cat .env*",
                "cat $D/.env",
                "cd sub && cat .env",
                "cd /r; cd sub; cat .env",
                'cd "/r" && cat .env',
                "cd $R && cat .env",
                "cd /r || cat .env",
                "cd /r & cat .env",
                "true; cd /r; cat .env",
                "pushd /r && cat .env",
                "env -C /r cat .env",
                "env --chdir=/r cat .env",
                "git -C /r diff .env",
                "make --directory=/r .env",
                r"find . -execdir cat .env \;",
            )
        ),
        (IN_REPO, "Grep", {"glob": ".env", "pattern": "x"}),
        (NO_CWD, "Bash", {"command": "cat .env"}),
        (NO_CWD, "Read", {"file_path": ".env"}),
    ],
)
def test_allowed_secret_still_asks_otherwise(
    allowance: Allowance, tool: str, tool_input: dict[str, Any]
) -> None:
    assert SECRET in _labels(reasons(tool, tool_input, allowance))


def test_allowed_secret_is_still_guarded_by_other_rules() -> None:
    assert reasons("Bash", {"command": "rm .env"}, IN_REPO) == (f"{DELETES}: rm .env",)


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Write", {"file_path": "/h/.claude/dev-standards.toml"}),
        ("Edit", {"file_path": "/h/.claude/dev-standards.toml"}),
        ("MultiEdit", {"file_path": "/h/.claude/dev-standards.toml"}),
        ("Bash", {"command": "echo x >> ~/.claude/dev-standards.toml"}),
        ("Bash", {"command": "sed -i s/a/b/ /h/.claude/DEV-STANDARDS.toml"}),
        ("Bash", {"command": "cat ~/.claude/dev-standards.toml"}),
        ("Bash", {"command": "X=dev-standards.toml"}),
        ("Bash", {"command": "echo x > ~/.claude/dev-stan*.toml"}),
        ("Bash", {"command": "cp x ~/.claude/dev-standards.{toml,txt}"}),
        ("Bash", {"command": "cp x ~/.claude/*.toml"}),
        ("Bash", {"command": "cp x ~/.claude/*"}),
    ],
)
def test_settings_edits_ask(tool: str, tool_input: dict[str, Any]) -> None:
    assert _labels(reasons(tool, tool_input)) == {SETTINGS}


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Read", {"file_path": "/h/.claude/dev-standards.toml"}),
        ("Grep", {"path": "/h/.claude/dev-standards.toml", "pattern": "x"}),
    ],
)
def test_settings_reads_pass(tool: str, tool_input: dict[str, Any]) -> None:
    assert reasons(tool, tool_input) == ()


@pytest.mark.parametrize("command", ["ls *.toml", "cat pyproject.toml", "cp x .claude/a.json"])
def test_other_toml_files_pass(command: str) -> None:
    assert reasons("Bash", {"command": command}) == ()


@pytest.mark.parametrize(
    ("cwd", "command"),
    [
        ("/r", "cd ~/.claude && echo x > *.toml"),
        ("/r", "cd ~/.claude && sed -i '' s/a/b/ *.*"),
        ("/r", "cd ~/.claude && cp evil.toml *"),
        ("/r", "cd /tmp; cd ~/.claude; cp x *.toml"),
        ("/r", "pushd ~/.claude && cp x *"),
        ("/r", "cd ~/.claude/sub && cp x ../*.toml"),
        ("/h/.claude", "cp x *.toml"),
        ("/h/.CLAUDE", "cp x *"),
    ],
)
def test_globs_that_expand_in_claude_ask(cwd: str, command: str) -> None:
    allowance = Allowance(home="/h", cwd=cwd)
    assert SETTINGS in _labels(reasons("Bash", {"command": command}, allowance))


@pytest.mark.parametrize(
    "command", ["ls *.toml", "cd sub && ls *.toml", "grep -n x *", "cd /tmp && cat *"]
)
def test_globs_elsewhere_pass(command: str) -> None:
    assert reasons("Bash", {"command": command}, Allowance(home="/h", cwd="/r")) == ()
