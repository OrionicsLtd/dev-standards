"""What the settings file shared with devgate changes for askfirst: secret files it lets
through, and repos where it is switched off."""

import posixpath
import re
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

from .secrets import expand_braces
from .shell import Command
from .wrappers import name

SETTINGS_NAME = "dev-standards.toml"
# A glob that also matches this names TOML files in general, unless it expands in a `.claude` dir.
SETTINGS_CONTROL = "file.toml"
CLAUDE_DIR = ".claude"
SECTION = "askfirst"
KEY = "allowed_secrets"
SWITCH = "enabled"
DIRECTORY_COMMANDS = frozenset({"cd", "pushd", "popd"})
DIRECTORY_OPTIONS = frozenset({"--chdir", "--directory", "-execdir", "-okdir"})
DIRECTORY_PREFIXES = ("--chdir=", "--directory=", "-C")
# Only an unquoted literal target counts: quotes stop `~` expansion, and `||` or `&` would leave
# the following command in the old directory.
LEADING_CD = re.compile(r"\s*cd[ \t]+((?:/|~/)[^\s;&|'\"$`\\*?\[()<>]*)[ \t]*(?:&&|;|\n)")
UNRESOLVABLE = re.compile(r"[$`*?\[]")


@dataclass(frozen=True)
class Allowance:
    """The allowed files as absolute normalised paths, and what `~/` and relative paths
    resolve against; with no `cwd`, a relative path names nothing. `into_claude` records that
    a Bash text may change into a `.claude` directory."""

    files: frozenset[str] = frozenset()
    home: str = ""
    cwd: str | None = None
    into_claude: bool = False

    def covers(self, path: str) -> bool:
        """Whether `path` names one of the allowed files exactly."""
        resolved = _resolve(path, self.home, self.cwd)
        return resolved is not None and resolved in self.files

    def for_shell(self, text: str, commands: Sequence[Command]) -> "Allowance":
        """This allowance for the Bash `text`, whose relative paths resolve where the shell runs
        them: the event's directory, a leading `cd`'s target, or nowhere when that's unknowable."""
        changing = tuple(command for command in commands if _changes_directory(command))
        if not changing:
            return self
        leading = LEADING_CD.match(text)
        cwd = (
            _resolve(leading.group(1), self.home, None) if leading and len(changing) == 1 else None
        )
        into_claude = any(_names_claude(word) for command in changing for word in command.words)
        return replace(self, cwd=cwd, into_claude=into_claude)

    def names_settings(self, path: str) -> bool:
        """Whether `path`, or a file a glob `path` would match, could be the settings file."""
        pure = PurePosixPath(path)
        in_claude = self._in_claude(pure.parent)
        return any(
            fnmatchcase(SETTINGS_NAME, name)
            and (in_claude or not fnmatchcase(SETTINGS_CONTROL, name))
            for name in expand_braces(pure.name.lower())
        )

    def _in_claude(self, directory: PurePosixPath) -> bool:
        """Whether a word in `directory` could expand inside a `.claude` directory."""
        if _names_claude(str(directory)):
            return True
        resolved = _resolve(str(directory), self.home, self.cwd)
        if resolved is None:
            return self.into_claude
        return _names_claude(resolved)


NOTHING = Allowance()


@dataclass(frozen=True)
class Settings:
    """The allowed files, and each repo's `enabled` value keyed by its absolute path. Where two
    keys name one repo, `True` wins: a doubtful switch keeps askfirst on."""

    files: frozenset[str] = frozenset()
    switches: Mapping[str, bool] = field(default_factory=dict)

    def resolved(self, resolve: Callable[[str], str]) -> "Settings":
        """These settings with every switch key mapped through `resolve`."""
        switches: dict[str, bool] = {}
        for key, value in self.switches.items():
            _merge(switches, resolve(key), value)
        return replace(self, switches=switches)

    def enabled(self, roots: Sequence[str]) -> bool:
        """Whether askfirst is on for a call whose repo roots are `roots`, main checkout first; a
        later root's own switch wins."""
        found = [self.switches[root] for root in roots if root in self.switches]
        return found[-1] if found else True


def _merge(switches: dict[str, bool], key: str, value: bool) -> None:
    switches[key] = switches.get(key, False) or value


def _names_claude(word: str) -> bool:
    """Whether `word`, or the value after its first `=`, is a path ending in a `.claude` dir."""
    path = word.partition("=")[2] or word
    return fnmatchcase(CLAUDE_DIR, PurePosixPath(path).name.lower())


def parse(text: str, home: str) -> Settings:
    """The settings `text` holds; a ValueError when askfirst's part of it is malformed. Other
    hooks' sub-tables are theirs to check."""
    files: set[str] = set()
    switches: dict[str, bool] = {}
    for repo, table in tomllib.loads(text).items():
        if not isinstance(table, dict):
            raise ValueError(f"{repo!r} is not a table")
        if SECTION not in table:
            continue
        section = table[SECTION]
        if not isinstance(section, dict) or set(section) - {KEY, SWITCH}:
            raise ValueError(f"{repo!r}.{SECTION} may hold only {KEY} and {SWITCH}")
        root = _resolve(repo, home, None)
        if root is None:
            raise ValueError(f"{repo!r} is not an absolute or ~/ path")
        if SWITCH in section:
            if not isinstance(section[SWITCH], bool):
                raise ValueError(f"{repo!r}.{SECTION}.{SWITCH} must be true or false")
            _merge(switches, root, section[SWITCH])
        entries = section.get(KEY, [])
        if not isinstance(entries, list) or not all(_relative(entry) for entry in entries):
            raise ValueError(f"{repo!r}.{SECTION}.{KEY} must list paths relative to the repo")
        files.update(posixpath.normpath(posixpath.join(root, entry)) for entry in entries)
    return Settings(frozenset(files), switches)


def _relative(entry: object) -> bool:
    return isinstance(entry, str) and bool(entry) and not entry.startswith(("/", "~"))


def _resolve(path: str, home: str, cwd: str | None) -> str | None:
    """`path` as an absolute normalised path, or None when it can't be known without a shell."""
    if not path or UNRESOLVABLE.search(path):
        return None
    if path.startswith("~/"):
        if not home:
            return None
        path = posixpath.join(home, path[2:])
    elif path.startswith("~"):
        return None
    elif not path.startswith("/"):
        if cwd is None:
            return None
        path = posixpath.join(cwd, path)
    return posixpath.normpath(path)


def _changes_directory(command: Command) -> bool:
    return (bool(command.argv) and name(command.argv[0]) in DIRECTORY_COMMANDS) or any(
        word in DIRECTORY_OPTIONS or word.startswith(DIRECTORY_PREFIXES) for word in command.words
    )
