"""Which `git` calls change repository state or its remote."""

import re
from collections.abc import Callable, Sequence
from itertools import takewhile

ALWAYS = frozenset(
    {
        "am",
        "apply",
        "checkout",
        "cherry-pick",
        "clean",
        "commit",
        "filter-branch",
        "filter-repo",
        "gc",
        "merge",
        "mv",
        "prune",
        "pull",
        "push",
        "rebase",
        "reset",
        "restore",
        "revert",
        "rm",
        "submodule",
        "switch",
        "symbolic-ref",
        "update-ref",
    }
)
# Intent-to-add records that a path will be added, never its content.
ADD_INTENT = frozenset({"-N", "--intent-to-add"})
VALUE_GLOBALS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"})
BRANCH_LONG = frozenset({"--delete", "--move", "--force"})
BRANCH_SHORT = frozenset("dDmMfC")
STASH_READS = frozenset({"list", "show"})
TAG_LISTING = frozenset(
    {
        "-l",
        "--list",
        "-n",
        "--contains",
        "--no-contains",
        "--merged",
        "--no-merged",
        "--points-at",
        "-v",
        "--verify",
    }
)
TAG_LINES = re.compile(r"-n[0-9]+")
# These only shape a listing, but given a tag name git creates the tag, so they list only alone.
TAG_DISPLAY = frozenset(
    {
        "--sort",
        "--format",
        "--column",
        "--no-column",
        "--color",
        "--no-color",
        "-i",
        "--ignore-case",
        "--omit-empty",
    }
)
CONFIG_WRITE_OPTIONS = frozenset(
    {
        "--unset",
        "--unset-all",
        "--add",
        "--replace-all",
        "--remove-section",
        "--rename-section",
        "--edit",
        "-e",
    }
)
CONFIG_WRITE_ACTIONS = frozenset({"set", "unset", "edit", "rename-section", "remove-section"})
CONFIG_READ_OPTIONS = frozenset({"--get", "--get-all", "--get-regexp", "--list", "-l"})
CONFIG_READ_ACTIONS = frozenset({"get", "list"})
CONFIG_VALUE_OPTIONS = frozenset({"-f", "--file", "--blob", "--type", "--default"})
REFLOG_WRITES = frozenset({"expire", "delete"})
REMOTE_WRITES = frozenset(
    {"add", "remove", "rm", "rename", "set-url", "set-head", "set-branches", "prune"}
)
WORKTREE_WRITES = frozenset({"remove", "move", "prune"})
WORKTREE_FORCE = frozenset({"-B", "-f", "--force"})


def writes(args: Sequence[str]) -> bool:
    """Whether `git <args>` changes the repository, its history or its remote."""
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in VALUE_GLOBALS else 1
    if index >= len(args):
        return False
    subcommand, rest = args[index], tuple(args[index + 1 :])
    if subcommand in ALWAYS:
        return True
    check = CONDITIONAL.get(subcommand)
    return check is not None and check(rest)


def _first_positional(rest: Sequence[str]) -> str | None:
    return next((word for word in rest if not word.startswith("-")), None)


def _add(rest: Sequence[str]) -> bool:
    options = {word for word in takewhile(lambda word: word != "--", rest) if word.startswith("-")}
    return not (options and options <= ADD_INTENT)


def _branch(rest: Sequence[str]) -> bool:
    return any(
        word in BRANCH_LONG
        or (word.startswith("-") and not word.startswith("--") and bool(BRANCH_SHORT & set(word)))
        for word in rest
    )


def _stash(rest: Sequence[str]) -> bool:
    return _first_positional(rest) not in STASH_READS


def _tag(rest: Sequence[str]) -> bool:
    listing = any(
        word.partition("=")[0] in TAG_LISTING or TAG_LINES.fullmatch(word) for word in rest
    )
    display_only = all(word.partition("=")[0] in TAG_DISPLAY for word in rest)
    return not (listing or display_only)


def _config(rest: Sequence[str]) -> bool:
    options: list[str] = []
    arguments: list[str] = []
    index = 0
    while index < len(rest):
        word = rest[index]
        if word in CONFIG_VALUE_OPTIONS:
            index += 2
            continue
        (options if word.startswith("-") else arguments).append(word)
        index += 1
    names = {option.partition("=")[0] for option in options}
    action = arguments[0] if arguments else None
    if names & CONFIG_WRITE_OPTIONS or action in CONFIG_WRITE_ACTIONS:
        return True
    if names & CONFIG_READ_OPTIONS or action in CONFIG_READ_ACTIONS:
        return False
    return len(arguments) >= 2


def _reflog(rest: Sequence[str]) -> bool:
    return _first_positional(rest) in REFLOG_WRITES


def _remote(rest: Sequence[str]) -> bool:
    return _first_positional(rest) in REMOTE_WRITES


def _worktree(rest: Sequence[str]) -> bool:
    action = _first_positional(rest)
    return action in WORKTREE_WRITES or (action == "add" and bool(WORKTREE_FORCE & set(rest)))


CONDITIONAL: dict[str, Callable[[Sequence[str]], bool]] = {
    "add": _add,
    "branch": _branch,
    "stash": _stash,
    "tag": _tag,
    "config": _config,
    "reflog": _reflog,
    "remote": _remote,
    "worktree": _worktree,
}
