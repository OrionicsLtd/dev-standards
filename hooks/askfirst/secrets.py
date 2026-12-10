"""Recognise paths and globs that likely name a secret: env files, keys, credentials."""

import re
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

ENV_TEMPLATES = frozenset({".env.example", ".env.sample", ".env.template", ".env.dist"})
KEY_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
SSH_KEYS = ("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa")
NAMED = frozenset({".netrc", ".pgpass"})
# A glob asks when it could match one of these, unless it also matches a control.
PROBES = (
    ".env",
    ".env.local",
    "x.pem",
    "x.key",
    "x.p12",
    "x.pfx",
    *SSH_KEYS,
    "credentials.json",
    *NAMED,
)
# A glob that matches ordinary files of a generic type is not aimed at secrets.
CONTROLS = ("file.txt", "file.json")
GLOB_CHARS = re.compile(r"[*?\[]")
GLOB_PARTS = re.compile(r"\[[^\]]*\]|[*?]")
LETTER = re.compile(r"[a-z]")
BRACE = re.compile(r"\{([^{}]*,[^{}]*)\}")


def is_secret(path: str) -> bool:
    """Whether `path`, or a file a glob `path` would match, likely holds a secret."""
    base = PurePosixPath(path).name.lower()
    return any(
        _secret_glob(name) if GLOB_CHARS.search(name) else _secret_name(name)
        for name in expand_braces(base)
    )


def _secret_name(name: str) -> bool:
    if name == ".env" or (name.startswith(".env.") and name not in ENV_TEMPLATES):
        return True
    if name.endswith(KEY_SUFFIXES) or name in NAMED:
        return True
    if any(
        name == key or (name.startswith(f"{key}.") and name != f"{key}.pub") for key in SSH_KEYS
    ):
        return True
    return fnmatchcase(name, "credentials*.json")


def _secret_glob(pattern: str) -> bool:
    if not LETTER.search(GLOB_PARTS.sub("", pattern)) or any(
        fnmatchcase(control, pattern) for control in CONTROLS
    ):
        return False
    return any(fnmatchcase(probe, pattern) for probe in PROBES)


def expand_braces(name: str) -> tuple[str, ...]:
    """One level of `{a,b}` expansion, which the shell does before globbing."""
    match = BRACE.search(name)
    if match is None:
        return (name,)
    head, tail = name[: match.start()], name[match.end() :]
    return tuple(f"{head}{choice}{tail}" for choice in match.group(1).split(","))
