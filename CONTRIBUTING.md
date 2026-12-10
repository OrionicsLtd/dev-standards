# Contributing

This repository holds to the standards it ships. The skills in [`skills/`](skills) and
the working agreement in [`CLAUDE.md`](CLAUDE.md) apply to changes here too, and the
quality gate checks them.

## Setup

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/). Install the
development tools once:

```bash
uv sync
```

They live in the `dev` dependency group, so installing the plugin never pulls them
in. The hooks and the `security-advisories` scripts use only the standard library;
keep it that way, and add a tool you need for development to the `dev` group (see
[`dependency-safety`](skills/dependency-safety/SKILL.md)).

## Checks

Run these from the root before you open a pull request:

```bash
uv run ruff check . && uv run ruff format --check .
```

```bash
uv run pyright
```

```bash
uv run pytest -n auto
```

The test run covers every suite offline: the hooks, the `security-advisories`
scripts, a routing eval over the skill descriptions and a lint of the skill, agent,
hook and plugin files. With devgate installed, its `Stop` hook runs the same tools
whenever a Claude session changes code here: ruff on the Python files the turn
changed, pyright reporting on those files, and the whole test suite.

## What a change carries

- **Code** follows [`coding-standards`](skills/coding-standards/SKILL.md): small
  modules, type hints, a pure core with I/O at the edges.
- **Tests** follow [`testing`](skills/testing/SKILL.md). A test directory without an
  `__init__.py` imports its modules by file name, and every suite runs in one
  session, so give a new test or helper module a name no other test directory uses.
- **Specs** cover one area each and are listed in the
  [specs index](docs/specs/README.md); most live in [`docs/specs/`](docs/specs). A
  change to an area edits that area's spec in the same pull request (see
  [`spec-writing`](skills/spec-writing/SKILL.md) and
  [`docs-maintenance`](skills/docs-maintenance/SKILL.md)).
- **A new skill** needs `evals/<skill>.json` with at least one prompt, or the suite
  fails; [`evals/README.md`](evals/README.md) explains the format.
- **Commits** read `type: summary`, with a body that says why.
