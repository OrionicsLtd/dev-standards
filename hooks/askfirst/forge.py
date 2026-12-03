"""Which `gh` and `glab` calls write to GitHub or GitLab: anything not known to only read."""

from collections.abc import Sequence

TOP_READS = frozenset({"--version", "version", "help", "status", "browse", "search"})
HELP = frozenset({"--help", "-h"})
READ_VERBS = frozenset({"list", "view", "status", "diff", "checks", "watch", "trace", "download"})
METHOD = ("-X", "--method")
FIELDS = frozenset({"-f", "-F", "--field", "--raw-field", "--input"})
SHORT_FIELDS = ("-f", "-F")


def writes(args: Sequence[str]) -> bool:
    """Whether `gh <args>` or `glab <args>` could change something on the forge."""
    if not args or HELP & set(args) or args[0] in TOP_READS:
        return False
    if args[0] == "auth":
        return tuple(args[1:2]) != ("status",)
    if args[0] == "api":
        return _api_writes(args[1:])
    return len(args) < 2 or args[1] not in READ_VERBS


def _api_writes(args: Sequence[str]) -> bool:
    """Whether an `api` call sends anything but a GET, in any spelling of its options."""
    for index, word in enumerate(args):
        option, equals, value = word.partition("=")
        if option in FIELDS or (word.startswith(SHORT_FIELDS) and len(word) > 2):
            return True
        if word in METHOD:
            method = args[index + 1] if index + 1 < len(args) else ""
        elif option in METHOD and equals:
            method = value
        elif word.startswith("-X") and len(word) > 2:
            method = word[2:].lstrip("=")
        else:
            continue
        if method.upper() != "GET":
            return True
    return False
