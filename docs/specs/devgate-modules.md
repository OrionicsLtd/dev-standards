---
status: built
description: devgate's limit on code modules per package — which new modules count as the session's, and when a crowded package blocks the end of a turn.
code: [hooks/devgate/gate.py, hooks/devgate/style.py, hooks/devgate/worktree.py]
verified: 1302de5
---

# devgate module limit

## Goal

A package with too many modules is hard to navigate, so devgate holds each package
to `max_modules` code modules (15 by default). The limit holds for every turn
that adds to a crowded package, however the new module was written: a block only
at the change that crosses the limit, counting only modules written with Edit or
Write, would let a package that grew through shell-written files, or crossed the
limit in a turn devgate gave up on, keep growing unchecked.

## Non-goals

- The 400-line file rule and its split backlog.
- Which files count as modules (`is_module`: code suffixes, not `__init__`, not
  `size_exempt` such as tests), and how a package's modules are counted on disk
  (`git ls-files --cached --others --exclude-standard`).
- Which turns are judged: only a turn in which the session wrote code or config
  lines through Edit or Write (`Scope.own`, from `gate.scope`) reaches the module limit.
  A turn that only edits Markdown or only runs shell commands is not judged.
- No retroactive block: modules already present when the session started don't
  block it, however crowded their package.
- The three-blocks give-up.

## Interface

- `state.Session.modules: dict[str, int] | None = None`: each package's module
  count when the session started, `None` for a session file written without it.
- `worktree.package_counts(root: Path, config: Config) -> dict[str, int]`: every
  package's module count, from one `git ls-files -z --cached --others
  --exclude-standard`, counting files that exist and pass `is_module`.
- `style.crowded(created: tuple[FileDiff, ...], modules: Mapping[str, int], start: Mapping[str, int] | None, config: Config) -> list[Finding]`:
  one finding per package that `created` adds a module to, that now holds more
  than `max_modules`, and that holds more than it did at session start, at the
  package's first created module, line 1:
  `<package>/ now holds <N> modules (limit <max>); group related modules into a subpackage`
  (`./` for the repository root).
- `gate.created(snap: Snapshot, baseline: Mapping[str, int], config: Config) -> tuple[FileDiff, ...]`:
  the files in the snapshot that are new (`is_new`), count as modules, and had no
  line in the session's baseline. The baseline's paths are derived once (the
  part of each `line_key` before `\0`).

## Requirements

**R1. A module new since the session started is the session's, however it was
written.** `created` returns every new module file in the snapshot
whose path has no line key in the session's baseline. A file written with Bash
(`cat > x.py`, `mv`, `cp`, a script) counts like one written with Write. An
untracked module that already held lines when the session started does not count.

**R2. A crowded package blocks when the session grew it.** When
the session has created a module in a package that now holds more than
`max_modules` modules and more than it held at session start, the stop blocks
with the `crowded` finding (Interface) under "Style rules", whether or not the
package was already over the limit at session start. A package no larger than at
start passes: a rename, a move within it, or a split that moves modules out.
Growth counts against session start, so a later turn in the same session blocks
again until the package is back to its start count or under the limit.

**R3. Modules counted only for the module limit.** R1's wider set
feeds only `worktree.module_counts` and `crowded`. Banned wording, file size, suppressions,
secrets, review and checks judge only the lines the session wrote through its
edit tools.

**R4. The start counts are recorded when the gate first sees the session.**
`session-start`, and a stop that adopts a session the gate never
saw start, store `package_counts` in `Session.modules`. A package absent then
counts as 0. For a session whose `modules` is `None` (a session file written
without it), a package's start count is its current count less the modules
`created` in it.

## Acceptance tests

| Req | Test | Level | Input → expected |
| --- | --- | --- | --- |
| R1 | `test_created_includes_new_modules_without_baseline_lines` | U | snapshot: new `pkg/a.py` (no baseline), new `pkg/b.py` with a baseline line, new `pkg/notes.md`, new `pkg/tests/test_a.py`, new `pkg/__init__.py`, changed tracked `pkg/c.py` → `("pkg/a.py",)` |
| R1 | `test_a_module_written_by_the_shell_crowds_its_package` | I | package at the limit (3); session writes `x.py` with the edit hook and creates `pkg/m3.py` directly on disk → stop blocks with `pkg/m3.py:1: pkg/ now holds 4 modules (limit 3)` |
| R1 | `test_untracked_module_at_session_start_does_not_count` *(added)* | I | committed `pkg` of 2, `pkg/m2.py` untracked with content before session start, limit 3; session writes `pkg/m3.py` → stop blocks naming `pkg/m3.py:1` (not `pkg/m2.py`) with `pkg/ now holds 4 modules (limit 3)` |
| R2 | `test_crowded_blocks_a_package_that_grew_past_the_limit` | U | `max_modules=3`; created `pkg/d.py` (now 4, start 3), `big/z.py` (now 9, start 8), `same/y.py` (now 9, start 9), `ok/b.py` (now 3, start 2) → findings for `pkg/d.py` and `big/z.py` only |
| R2 | `test_crowded_counts_every_new_module_a_change_adds_to_one_package` | U | created `m0.py`, `m1.py` at root; root now 6, start 4, limit 3 → one finding at `m0.py` |
| R4 | `test_crowded_without_start_counts_subtracts_the_created_modules` | U | start `None`; created `pkg/a.py`, `pkg/b.py`, pkg now 5, limit 3 → finding (start taken as 3); created `big/z.py`, big now 9 → finding (start 8) |
| R2 | `test_an_already_crowded_package_blocks` | I | committed package of 5, limit 3; session writes `pkg/m5.py` → stop blocks with `pkg/ now holds 6 modules (limit 3)` |
| R2 | `test_renaming_in_a_crowded_package_passes` | I | committed package of 5, limit 3; session `git mv pkg/m0.py pkg/n0.py` and writes `x.py` with the edit hook → stop passes |
| R2 | `test_a_grown_package_blocks_again_on_a_later_turn` | I | after `test_an_already_crowded_package_blocks`' block, the session writes `y.py` and stops with a report → still blocks for `pkg/` |
| R4 | `test_session_start_records_module_counts` | I | committed `pkg` of 2 and root of 1, `session-start` → the session file's `modules` is `{"pkg": 2, "": 1}` |
| R4 | `test_an_adopted_session_records_module_counts` | I | committed `pkg` of 2; a stop with no `session-start` → the session file's `modules` is `{"pkg": 2, "": 1}` |
| R3 | `test_shell_written_lines_are_not_judged_for_wording` *(added)* | I | session writes `a.py` with the edit hook, and creates `pkg2/b.py` on disk holding `# as requested by the user`; package under the limit → stop passes (no banned-wording finding) |

## Edge cases

- *(added)* Another session sharing the checkout creates a module during this
  session: it counts as this session's under R1. Accepted: sessions normally run
  in their own worktree, and the block names the package, not who wrote it.
- *(added)* The user creates a module by hand mid-session: counts, as above.
- *(added)* A new module that is empty: it has no lines, so it is never in a
  baseline and always counts as created. An empty untracked module that existed at
  session start therefore counts too; out of scope.
- *(added)* A module moved with `git mv` within a package: the count is unchanged,
  so it passes (R2).
- *(added)* A mid-session `git commit` of new modules: they stop being new, so
  they stop counting as created and the block lifts. Accepted; the working
  agreement already forbids commits while work is in progress.
- *(added)* An untracked module over 1 MB (`MAX_UNTRACKED_BYTES`) or not UTF-8:
  `_untracked` skips it, so
  it is never created. Accepted for source files.
- *(added)* Splitting a crowded package into subpackages: the new subpackages'
  modules are new; each subpackage is counted on its own, so a split that leaves
  every package at or under the limit passes.
- *(user)* A session that grew a package through heredocs and `mv`: R1, R2.
- A session that only ran shell commands: never gated (Non-goals).

## Data and domain

- `max_modules` default 15, settable per repo in `~/.claude/dev-standards.toml`
  (`docs/quality-gate.md`).
- Why shell-written modules count: in an observed session, a package grew from
  15 to 55 modules over three days without one block, and most of its new modules
  were written by heredocs and `mv`/`cp`/`git` in Bash rather than by Write.

## Wiring

- `hooks/devgate/gate.py`: `created`, kept in `Scope.created` by `scope`;
  `evaluate` passes `Scope.created`, `Facts.modules` and `Session.modules` to
  `style.crowded`, and its findings to `_style`.
- `hooks/devgate/worktree.py`: `package_counts`, and `module_counts`, which
  counts the packages of `Scope.created` for `Facts.modules`.
- `hooks/devgate/state.py`: `Session.modules`.
- `hooks/devgate/cli.py`: `_session_start` and the adoption in `_stop` record
  `package_counts`; `_gather` fills `Facts.modules`.
- `hooks/devgate/style.py`: `crowded`.
- `hooks/devgate/tests/test_rules.py`, `hooks/devgate/tests/test_gate.py`.
- `docs/quality-gate.md`: the devgate row of the table and the paragraph on
  `max_modules`.

## Decisions

| Decision | Settled by | Rests on |
| --- | --- | --- |
| Block every turn that adds a module to a crowded package | user | a crossing-only rule let a package go from 27 to 55 |
| "Adds" means net growth since session start, not any new path | user | renames and splits of a crowded package must pass |
| Only turns with code written through Edit/Write are judged | user | the gate's trigger for every other rule |
| Start counts kept in the session file; a session without them falls back to current less created | default, stated | the growth rule needs the count at start; `None` keeps session files written without it readable |
| Count modules new since session start, however written | user | most new modules in the case above came from Bash |
| "Present at start" = the path has a line in the baseline | default, stated | the baseline already holds every untracked line at start; no state-format change |
| The wider count feeds only the module limit | default, stated | other rules judge text, and shell-written text may not be the session's |
| The give-up message is the same as for every other block | user | — |

## Open questions

None.
