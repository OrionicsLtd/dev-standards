"""Strip the commands that only run another command (`env`, `sudo`, `xargs`, …) off argv."""

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh"})
SHELL_VALUE_OPTIONS = frozenset({"-o", "-O", "+o", "+O"})
LOOKUP_ONLY = frozenset({"-v", "-V"})
SPLIT_STRING = frozenset({"-S", "--split-string"})


@dataclass(frozen=True)
class _Wrapper:
    value_options: frozenset[str] = frozenset()
    then_skip: int = 0


WRAPPERS = {
    "env": _Wrapper(frozenset({"-u", "-C", "-S", "--unset", "--chdir", "--split-string"})),
    "command": _Wrapper(),
    "builtin": _Wrapper(),
    "nohup": _Wrapper(),
    "exec": _Wrapper(frozenset({"-a"})),
    "time": _Wrapper(),
    "nice": _Wrapper(frozenset({"-n", "--adjustment"})),
    "timeout": _Wrapper(frozenset({"-k", "--kill-after", "-s", "--signal"}), then_skip=1),
    "sudo": _Wrapper(frozenset({"-u", "-g", "-C", "-D", "-R", "-h", "-p", "-r", "-t", "-U"})),
    "xargs": _Wrapper(frozenset({"-n", "-I", "-L", "-P", "-d", "-E", "-s", "-a"})),
    "rtk": _Wrapper(),
}

Option = tuple[str, str | None]


def name(word: str) -> str:
    """The executable a word names, so `/bin/rm` counts as `rm`."""
    return PurePosixPath(word).name


def unwrap(words: Sequence[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The argv left once every wrapper is removed, and any command text it runs in turn
    (`bash -c`, `eval`). An empty argv means the words run nothing."""
    rest = tuple(words)
    while True:
        while rest and ASSIGNMENT.match(rest[0]):
            rest = rest[1:]
        if not rest:
            return (), ()
        executable = name(rest[0])
        if executable in SHELLS:
            return rest, _shell_command(rest[1:])
        if executable == "eval":
            return rest[:1], (" ".join(rest[1:]),) if len(rest) > 1 else ()
        wrapper = WRAPPERS.get(executable)
        if wrapper is None:
            return rest, ()
        options, rest = _options(rest[1:], wrapper.value_options)
        flags = {option for option, _ in options}
        if executable == "command" and flags & LOOKUP_ONLY:
            return (), ()
        split = tuple(
            word
            for option, value in options
            if option in SPLIT_STRING
            for word in shlex.split(value or "")
        )
        rest = (*split, *rest[wrapper.then_skip :])
        if executable == "rtk" and rest[:1] == ("proxy",):
            rest = rest[1:]


def _options(
    words: Sequence[str], value_options: frozenset[str]
) -> tuple[tuple[Option, ...], tuple[str, ...]]:
    """A wrapper's options as (option, value) pairs, and the words after them."""
    parsed: list[Option] = []
    index = 0
    while index < len(words):
        word = words[index]
        if word == "--":
            index += 1
            break
        if not word.startswith("-") or word == "-":
            break
        option, equals, value = word.partition("=")
        if word.startswith("--") and equals and option in value_options:
            parsed.append((option, value))
        elif word in value_options:
            parsed.append((word, words[index + 1] if index + 1 < len(words) else None))
            index += 1
        elif not word.startswith("--") and word[:2] in value_options:
            parsed.append((word[:2], word[2:]))
        else:
            parsed.append((word, None))
        index += 1
    return tuple(parsed), tuple(words[index:])


def _shell_command(args: Sequence[str]) -> tuple[str, ...]:
    """The text a shell runs with `-c`, found after a single-dash option word containing `c`."""
    has_command = False
    index = 0
    while index < len(args):
        word = args[index]
        if word in SHELL_VALUE_OPTIONS:
            index += 2
        elif word == "--":
            index += 1
            break
        elif word.startswith(("-", "+")) and len(word) > 1:
            single_dash = word.startswith("-") and not word.startswith("--")
            has_command = has_command or (single_dash and "c" in word[1:])
            index += 1
        else:
            break
    return (args[index],) if has_command and index < len(args) else ()
