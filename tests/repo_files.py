"""Read this repository's skills, agents and reviewer wiring, and lint them.

`read_repo` reads the files once; each check is a pure function over what it read, returning a
tuple of problem strings, empty when the repository is clean.
"""

import ast
import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

FENCE = "---"
FOLDED = (">-", ">")
SKILL_FILE = "SKILL.md"
GATE = "hooks/devgate/gate.py"
SETTINGS = "settings.example.json"
PLUGIN_HOOKS = "hooks/hooks.json"
MANIFEST = ".claude-plugin/plugin.json"
MARKETPLACE = ".claude-plugin/marketplace.json"
USER_HOOKS_DIR = '"$HOME/.claude/hooks/'
PLUGIN_HOOKS_DIR = '"${CLAUDE_PLUGIN_ROOT}/hooks/'
DEVGATE_SUBAGENT_STOP = re.compile(r'run_devgate\.py"?\s+subagent-stop\b')
SKILL_PATH = re.compile(r"skills/([a-z0-9-]+)/")
AGENT_PATH = re.compile(r"agents/([a-z0-9-]+)\.md")
NAME_TOKEN = re.compile(r"`([a-z0-9]+(?:-[a-z0-9]+)+)`")


@dataclass(frozen=True)
class Doc:
    """A skill or agent: the name it is filed under, its file and its description."""

    name: str
    path: Path
    description: str


@dataclass(frozen=True)
class RepoFiles:
    """What the checks read: skill directory names, agent file stems, the files that may refer
    to them, and the text of every file read, by path relative to the root (absent if missing)."""

    skill_dirs: tuple[str, ...]
    agents: tuple[str, ...]
    referring: tuple[str, ...]
    texts: Mapping[str, str]


def parse_frontmatter(text: str) -> dict[str, str] | None:
    """The `key: value` pairs between the opening `---` fences, or None without them.

    Handles the two forms the repository uses: plain values and `>-` / `>` folded blocks.
    """
    lines = text.splitlines()
    if not lines or lines[0] != FENCE or FENCE not in lines[1:]:
        return None
    fields: dict[str, list[str]] = {}
    key = ""
    for line in lines[1 : lines.index(FENCE, 1)]:
        if line.startswith(" ") and key:
            fields[key].append(line.strip())
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        fields[key] = [] if value in FOLDED else [value]
    return {name: " ".join(parts) for name, parts in fields.items()}


def _skill_dirs(root: Path) -> list[Path]:
    return sorted(path for path in (root / "skills").glob("*") if path.is_dir())


def _agent_files(root: Path) -> list[Path]:
    return sorted((root / "agents").glob("*.md"))


def _doc(name: str, path: Path) -> Doc | None:
    fields = parse_frontmatter(path.read_text()) if path.is_file() else None
    if not fields or not fields.get("name") or not fields.get("description"):
        return None
    return Doc(name, path, fields["description"])


def load_skills(root: Path) -> tuple[Doc, ...]:
    """Skills with a readable `SKILL.md`, by directory name; `name_problems` reports the rest."""
    docs = (_doc(path.name, path / SKILL_FILE) for path in _skill_dirs(root))
    return tuple(doc for doc in docs if doc)


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _referring_files(root: Path) -> Iterator[Path]:
    yield from sorted((root / "skills").rglob("*.md"))
    yield from _agent_files(root)
    yield from (path for path in (root / "CLAUDE.md", root / "README.md") if path.is_file())
    yield from sorted((root / "docs").glob("*.md"))


def read_repo(root: Path) -> RepoFiles:
    """Read the skill, agent, reference and wiring files the checks look at."""
    skill_dirs, agent_files = _skill_dirs(root), _agent_files(root)
    referring = tuple(_referring_files(root))
    wiring = (root / name for name in (GATE, SETTINGS, PLUGIN_HOOKS, MANIFEST, MARKETPLACE))
    paths = (*(path / SKILL_FILE for path in skill_dirs), *referring, *wiring)
    return RepoFiles(
        skill_dirs=tuple(path.name for path in skill_dirs),
        agents=tuple(path.stem for path in agent_files),
        referring=tuple(_relative(root, path) for path in referring),
        texts={
            _relative(root, path): path.read_text()
            for path in dict.fromkeys(paths)
            if path.is_file()
        },
    )


def _skill_file(name: str) -> str:
    return f"skills/{name}/{SKILL_FILE}"


def _agent_file(name: str) -> str:
    return f"agents/{name}.md"


def _name_problem(
    texts: Mapping[str, str], where: str, expected: str, *, needs_description: bool
) -> str | None:
    if where not in texts:
        return f"{where}: missing"
    fields = parse_frontmatter(texts[where])
    if fields is None:
        return f"{where}: no frontmatter"
    if fields.get("name") != expected:
        return f"{where}: name {fields.get('name')!r} should be {expected!r}"
    if needs_description and not fields.get("description"):
        return f"{where}: no description"
    return None


def name_problems(repo: RepoFiles) -> tuple[str, ...]:
    """Skills whose name differs from their directory, agents whose name differs from their file."""
    skills = (
        _name_problem(repo.texts, _skill_file(name), name, needs_description=True)
        for name in repo.skill_dirs
    )
    agents = (
        _name_problem(repo.texts, _agent_file(name), name, needs_description=False)
        for name in repo.agents
    )
    return tuple(problem for problem in (*skills, *agents) if problem)


def length_problems(skills: Iterable[Doc], limit: int) -> tuple[str, ...]:
    """Skill descriptions longer than `limit` characters."""
    return tuple(
        f"{skill.name}: description is {len(skill.description)} characters, over {limit}"
        for skill in skills
        if len(skill.description) > limit
    )


def reference_problems(repo: RepoFiles, allowed: frozenset[str]) -> tuple[str, ...]:
    """References to skills, agents or hyphenated names that do not exist."""
    skills, agents = set(repo.skill_dirs), set(repo.agents)
    names = skills | agents | allowed
    problems = []
    for where in repo.referring:
        for number, line in enumerate(repo.texts[where].splitlines(), start=1):
            problems += [
                f"{where}:{number}: skills/{name}/ is not a skill directory"
                for name in SKILL_PATH.findall(line)
                if name not in skills
            ]
            problems += [
                f"{where}:{number}: agents/{name}.md is not an agent file"
                for name in AGENT_PATH.findall(line)
                if name not in agents
            ]
            problems += [
                f"{where}:{number}: `{name}` is not a skill, agent or allowed name"
                for name in NAME_TOKEN.findall(line)
                if name not in names
            ]
    return tuple(problems)


def _gate_constant(source: str, name: str) -> str | None:
    for node in ast.parse(source).body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node.value.value
    return None


def _devgate_matchers(settings: dict) -> list[str | None]:
    return [
        entry.get("matcher")
        for entry in settings.get("hooks", {}).get("SubagentStop", [])
        if any(DEVGATE_SUBAGENT_STOP.search(hook.get("command", "")) for hook in entry["hooks"])
    ]


def reviewer_problems(repo: RepoFiles) -> tuple[str, ...]:
    """Disagreements between gate.py's REVIEWER, its agent file and the SubagentStop matcher."""
    reviewer = _gate_constant(repo.texts[GATE], "REVIEWER")
    if reviewer is None:
        return (f"{GATE}: no string REVIEWER assignment",)
    problems = []
    agent = _agent_file(reviewer)
    if problem := _name_problem(repo.texts, agent, reviewer, needs_description=False):
        problems.append(problem)
    problems += _matcher_problems(json.loads(repo.texts[SETTINGS]), reviewer, SETTINGS)
    return tuple(problems)


def _matcher_problems(settings: dict, name: str, label: str) -> list[str]:
    matchers = _devgate_matchers(settings)
    if not matchers:
        return [f"{label}: no SubagentStop entry runs devgate's subagent-stop"]
    return [
        f"{label}: SubagentStop matcher {matcher!r} does not match {name!r}"
        for matcher in matchers
        if not _matches(matcher, name)
    ]


def _matches(matcher: str | None, name: str) -> bool:
    try:
        return matcher is not None and re.fullmatch(matcher, name) is not None
    except re.error:
        return False


def _hook_entries(settings: dict, hooks_dir: str) -> list[tuple[str, str | None, str, int | None]]:
    """Each hook as (event, matcher, command, timeout), with its scripts' directory made neutral.

    SubagentStop matchers name the reviewer differently per install, so `plugin_problems` checks
    them on their own and they are left out here.
    """
    return [
        (
            event,
            None if event == "SubagentStop" else entry.get("matcher"),
            hook.get("command", "").replace(hooks_dir, '"<hooks>/'),
            hook.get("timeout"),
        )
        for event, entries in settings.get("hooks", {}).items()
        for entry in entries
        for hook in entry["hooks"]
    ]


def plugin_problems(repo: RepoFiles) -> tuple[str, ...]:
    """Disagreements between the plugin manifests, gate.py's PLUGIN and the plugin's hooks."""
    source = repo.texts[GATE]
    plugin, reviewer = _gate_constant(source, "PLUGIN"), _gate_constant(source, "REVIEWER")
    if plugin is None or reviewer is None:
        return (f"{GATE}: no string PLUGIN and REVIEWER assignments",)
    problems = []
    name = json.loads(repo.texts[MANIFEST]).get("name")
    if name != plugin:
        problems.append(f"{MANIFEST}: name {name!r} should be {plugin!r}")
    marketplace = json.loads(repo.texts[MARKETPLACE])
    listed = [entry.get("name") for entry in marketplace["plugins"]]
    if plugin not in listed:
        problems.append(f"{MARKETPLACE}: lists {listed}, not {plugin!r}")
    plugin_hooks = json.loads(repo.texts[PLUGIN_HOOKS])
    problems += _matcher_problems(plugin_hooks, f"{plugin}:{reviewer}", PLUGIN_HOOKS)
    user = _hook_entries(json.loads(repo.texts[SETTINGS]), USER_HOOKS_DIR)
    if user != _hook_entries(plugin_hooks, PLUGIN_HOOKS_DIR):
        problems.append(f"{PLUGIN_HOOKS}: hooks differ from {SETTINGS}")
    return tuple(problems)
