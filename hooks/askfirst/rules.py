"""Decide whether a tool call asks first, and why, in the order the reasons are found."""

import re
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from . import forge, git, shell
from .secrets import is_secret
from .wrappers import name

DELETES = "deletes files"
GIT = "changes git state"
FORGE = "writes to GitHub or GitLab"
SECRET = "touches a likely secret file"
DELETERS = frozenset({"rm", "rmdir", "unlink", "shred", "trash"})
FORGES = frozenset({"gh", "glab"})
EXEC_ACTIONS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
EXEC_ENDS = frozenset({";", "+"})
FILE_TOOLS = frozenset({"Read", "Edit", "MultiEdit", "Write"})
SHOWN_LIMIT = 80
WHITESPACE = re.compile(r"\s+")


def reasons(tool_name: str, tool_input: Mapping[str, Any]) -> tuple[str, ...]:
    """Each reason this call should ask first, without duplicates; empty to let it through."""
    return tuple(dict.fromkeys(_found(tool_name, tool_input)))


def _found(tool_name: str, tool_input: Mapping[str, Any]) -> Iterator[str]:
    if tool_name == "Bash":
        command = tool_input.get("command", "")
        if not isinstance(command, str):
            raise TypeError("the Bash command is not a string")
        for parsed in shell.parse(command):
            yield from _command_reasons(parsed.argv)
            yield from _secret_words(parsed.words)
    elif tool_name in FILE_TOOLS:
        yield from _secret_paths(tool_input.get("file_path"))
    elif tool_name == "Grep":
        yield from _secret_paths(tool_input.get("path"), tool_input.get("glob"))


def _command_reasons(argv: Sequence[str]) -> Iterator[str]:
    if not argv:
        return
    executable, args = name(argv[0]), argv[1:]
    if executable in DELETERS:
        yield f"{DELETES}: {_shown(argv)}"
    elif executable == "find":
        yield from _find(argv)
    elif executable == "git" and git.writes(args):
        yield f"{GIT}: {_shown(argv)}"
    elif executable in FORGES and forge.writes(args):
        yield f"{FORGE}: {_shown(argv)}"


def _find(argv: Sequence[str]) -> Iterator[str]:
    """The reasons of the commands `find` runs, or its own when it deletes by itself."""
    inner = tuple(
        reason
        for words in _exec_commands(argv[1:])
        for command in shell.from_words(words)
        for reason in _command_reasons(command.argv)
    )
    if inner:
        yield from inner
    elif "-delete" in argv:
        yield f"{DELETES}: {_shown(argv)}"


def _exec_commands(args: Sequence[str]) -> Iterator[tuple[str, ...]]:
    """The words of each `-exec`-style action, up to its `;` or `+`."""
    words: list[str] | None = None
    for word in args:
        if words is None:
            if word in EXEC_ACTIONS:
                words = []
        elif word in EXEC_ENDS:
            yield tuple(words)
            words = None
        else:
            words.append(word)
    if words:
        yield tuple(words)


def _secret_words(words: Sequence[str]) -> Iterator[str]:
    """Words, or the value after a word's first `=`, that name a likely secret file."""
    for word in words:
        candidates = (word, word.partition("=")[2]) if "=" in word else (word,)
        match = next(
            (candidate for candidate in candidates if candidate and is_secret(candidate)), None
        )
        if match is not None:
            yield f"{SECRET}: {match}"


def _secret_paths(*values: object) -> Iterator[str]:
    for value in values:
        if isinstance(value, str) and is_secret(value):
            yield f"{SECRET}: {value}"


def _shown(argv: Sequence[str]) -> str:
    text = WHITESPACE.sub(" ", " ".join(argv))
    return text if len(text) <= SHOWN_LIMIT else f"{text[:SHOWN_LIMIT]}…"
