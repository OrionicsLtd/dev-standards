# Installing without the plugin

The plugin is the easy route (see the [README](../README.md#install)). If you'd
rather copy files, the repository is laid out like a `.claude/` directory, so each
part maps directly onto its destination:

```text
CLAUDE.md               → ~/.claude/CLAUDE.md
skills/<name>/SKILL.md  → ~/.claude/skills/<name>/SKILL.md
agents/*.md             → ~/.claude/agents/
hooks/                  → ~/.claude/hooks/
settings.example.json   → merge into ~/.claude/settings.json
```

Copy what you need into `~/.claude/` to use it in every project, or into a
project's own `.claude/` to use it there only:

```bash
# Skills only
cp -R skills ~/.claude/

# Everything, including the quality gate
cp -R skills agents hooks ~/.claude/
cp -n CLAUDE.md ~/.claude/CLAUDE.md   # -n keeps an existing one; merge by hand instead
```

`cp -R` merges into existing directories and overwrites files with the same name.
The quality gate, the context hooks and askfirst also need the `hooks` block from
[`settings.example.json`](../settings.example.json) merged into
`~/.claude/settings.json`; add its entries to any event lists you already have
rather than replacing them. Repeat that merge after each update, because a missing
entry quietly switches off part of the gate. Agents load when a session starts, so
start a new one afterwards.

Use one route or the other. With both the plugin and copied files, every skill and
agent appears twice and every hook runs twice, so askfirst asks twice for each
guarded call.

## Recommended: rtk

[rtk](https://github.com/rtk-ai/rtk) filters the output of shell commands (test
runs, `git`, linters, searches) before it reaches Claude. It is optional; nothing
here depends on it. It covers the Bash tool only: Read, Grep and Glob pass through
untouched, and the context hooks and askfirst are what cover Read.

```bash
brew install rtk
rtk init -g --hook-only --auto-patch
```

`rtk init -g` adds this entry to the `PreToolUse` list in `~/.claude/settings.json`:

```json
{ "matcher": "Bash", "hooks": [{ "type": "command", "command": "rtk hook claude" }] }
```

Without `--hook-only` it also writes `~/.claude/RTK.md` and adds an `@RTK.md` line
to `~/.claude/CLAUDE.md`, which teaches Claude rtk's own commands but edits the
working agreement this repository installs. Without `--auto-patch` it asks before
editing `settings.json` and, given no answer, only prints the entry to add by hand.
Restart Claude Code afterwards.

When a filter drops lines, the output carries a hint such as
`[+7 hidden: rtk recall e264d2dc8b48]`. `rtk recall <hash>` returns what was
dropped (`--full` for the whole output), and `rtk proxy <command>` runs a command
without filtering. Telemetry is off by default and sends nothing until you run
`rtk telemetry enable`.

## Requirements and tests

The quality gate, the context hooks and askfirst need `python3` 3.12 or newer on your
`PATH` and nothing else: they use only the standard library.

`security-advisories` also needs [`osv-scanner`](https://github.com/google/osv-scanner)
(`brew install osv-scanner`) and `python3` 3.12 or newer.

To work on this repository, install its development tools once with `uv sync`. They
live in the `dev` dependency group, so installing the plugin never pulls them in. From
the root, `uv run pytest -n auto` runs every suite offline: the hooks, the
`security-advisories` scripts, a routing eval over the skill descriptions and a lint of
the skill, agent, hook and plugin files. `uv run ruff check`, `uv run ruff format
--check` and `uv run pyright` are the other checks, and devgate runs all of them on
every change. The root `CLAUDE.md` applies to sessions working here as well;
[`evals/README.md`](../evals/README.md) explains how to add an eval case.
