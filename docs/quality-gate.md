# The quality gate

Instructions on their own tend to drift over a long session, so the quality gate
checks the work itself.

| Piece | What it does |
| --- | --- |
| [`CLAUDE.md`](../CLAUDE.md) | The working agreement, which Claude loads in every session once it is copied to `~/.claude/CLAUDE.md` (a plugin can't ship one). It defines what "done" means, how to brief a reviewer (the request, the spec and the evidence, never Claude's own case for the change), and when to suggest commits (once `diff-reviewer` passes, as the reviewer split them, never while work is in progress). It also sets the rules for comments and module size, and fixes the report format, which names the sibling paths ruled out and the problems left alone and ends with a `Not verified:` line. |
| [`agents/diff-reviewer.md`](../agents/diff-reviewer.md) | A read-only agent that reviews the uncommitted diff against the user's request and any spec, without seeing the session's context, and proposes how to split the change into commits. It runs on Haiku at high effort, which keeps reviews cheap. |
| [`agents/spec-reviewer.md`](../agents/spec-reviewer.md) | A read-only agent that reviews a spec against the request and the code it will change, before anything is built. It runs on Sonnet, because design gaps were where Haiku's reviews were weakest. |
| [`hooks/devgate`](../hooks/devgate) | A `Stop` hook that holds a turn open while the repository's own checks fail. It also blocks comments written in planning or conversation wording, lint and test suppressions that don't say why, possible secrets, non-test files pushed past 400 lines, new modules that leave a package over 15 and larger than when the session started, large changes that haven't been through `diff-reviewer`, and reports that lack their `Not verified:` line. |
| [`hooks/context`](../hooks/context) | Two hooks that keep the context window in check. Past 300k tokens, a `UserPromptSubmit` hook tells Claude to propose a new session, with a written handoff, when a request starts a new task. A `PreToolUse` hook on `Read` refuses a whole read of a text file over 400 lines and points Claude at a search and a sliced read instead; a read with an explicit `offset` or `limit` passes, as do subagents' reads and reads of images, PDFs and notebooks. Both thresholds are flags in the hook command, and both hooks fail open. |

## What the reviewers check

`diff-reviewer` works through its checklist in order of how often each kind of
defect has slipped through in practice. It starts with stale docs, edge cases,
unwired features and missed sibling paths. Those include per-row I/O inside a loop,
reads or fetches with no limit, and readers broken by a changed flag, output
column, file format or JSON shape. Then it checks spec coverage and code or tests
overfitted to the request's examples. After that it looks for tests that cannot
fail, pass only locally, mock the repository's own modules or leave an entry-point
change without an integration test, and for checks the change weakens unasked:
deleted tests or asserts, loosened ruff, pyright, pytest or coverage config, or a
skip added to an existing test. Finally it looks at comments and dead code.

The severity of each finding is tied to an input that would actually fail, and
each is tagged with how that input arises: by default, realistically, or only
through a hand edit, a bypass or an input the default run can't produce. That last
kind is always low. Low-severity findings are capped, and risks it couldn't confirm
are named rather than dropped. Defects that predate the change are tagged
`[pre-existing]` and left out of the verdict, which says whether a re-review is
needed. A re-review only checks the earlier findings, their fixes and what those
fixes could break, and adds nothing new below high. `CLAUDE.md` allows one
re-review, and a second only when that one finds a high.

`spec-reviewer` looks at whether the requirements are testable and feasible, at
edge cases (including concurrent workers and the rest of the category the
request's examples came from), at domain rules, which need independent worked
examples, at figures a model would otherwise have to compute, and at data sources
and wiring. It uses the same severity scale and reach tags as `diff-reviewer`,
names the risks it couldn't confirm in the same way, and limits a re-review to the
sections the revision changed. On an existing spec being amended, it reviews the
requirements added or changed, not those already built. `spec-writing` calls it
before any tests are written, and devgate ignores it, so a spec review never
stands in for a code review.

## How devgate decides

devgate only judges lines the session wrote itself through Edit and Write calls,
including those made by its subagents. A `PostToolUse` hook on
`Edit|MultiEdit|Write` records them, and without that hook the gate has nothing to
judge. Anything already uncommitted when the session started is left alone, as are
lines written by another session sharing the same checkout, so a session that only
runs commands is never gated. Edits made through the shell, such as `sed -i` or a
code generator, aren't seen at all.

Checks are detected from the files at the repository's root, so a repository
without any of them simply runs none:

| Found | Checks |
| --- | --- |
| ruff, pyright, mypy or pytest config | those tools, through `uv` or `poetry` when the project has a lock file; pytest with `-n auto` when the project's environment, reached through `uv`, `poetry` or `.venv`, imports pytest-xdist |
| `package.json` | its `format:check`/`fmt:check`, `lint`, `typecheck`/type-check and `test` scripts, through the package manager its lock file names |
| `go.mod` | `gofmt -d`, `go vet`, `go test`, and golangci-lint when it has a config and is installed |
| `Cargo.toml` | `cargo fmt --check`, `cargo clippy -- -D warnings`, `cargo test` |
| `foundry.toml` | `forge fmt --check`, `forge test` |
| `shellcheck` installed | `shellcheck` on the changed `.sh` files |

Each check runs only when the session changed a file of its own language, so a
TypeScript edit doesn't re-run pytest. Linters and type checkers only report on
the files the session wrote to, but test suites run whole, which means a test
that was already failing blocks every turn that touches that language. A tool
that isn't installed, or a script whose command isn't (exit status 127, as
before `npm install`), doesn't block: the report names it under `Not verified:`. Only
code and config lines count toward review or call for a `Not verified:` line;
Markdown and other prose don't. When the session has written 200 or more lines of
code or config that nobody has reviewed yet, `diff-reviewer` has to look at them
first. After three blocks in a row, devgate lets the turn end and reports what is
still open. Its state lives in `.git/devgate/`.

In the lines the session added to Python files, a `noqa`, `type: ignore` or
`pyright: ignore` must name the rule it silences and give a reason, as in
`# noqa: BLE001 - a broken gate must not wedge the session`. A
`pragma: no cover`, `pragma: no branch` or pytest `skip`, `skipif` or `xfail` must
give a reason. Lines it added to any file, Markdown included, are scanned for
secrets: known key prefixes, PEM private keys, mnemonics of 12, 15, 18, 21 or 24
words, and 64-hex keys on a line that names a key. The public Hardhat and Anvil
development keys and their mnemonic pass. The block names the kind of secret and
the line, never the text, and any line of check output that holds a possible
secret is hidden. A check whose tool isn't installed doesn't fail the turn, but the
report's `Not verified:` line has to name it.

A review covers the change as it stood when `diff-reviewer` was launched, which a
`PostToolUse` hook on `Agent` records against the agent's id. Edits made while a
background review is running therefore still need a review of their own. Without
that hook, a review covers the change as it stands when the reviewer reports back.
While a review is running, the turn may end without a report, and the change is
judged in full once the reviewer returns. A review that never reports stops
counting as running after `review_expiry` seconds.

A file that was already over the size limit doesn't block when a change makes it
longer. If it grows by more than `size_growth` lines (20 by default), it goes on a
split backlog in `.git/devgate/oversized.json`, which is shown at the start of
every session until the file has been split back under the limit.

A package over `max_modules` code modules (15 by default; `__init__` files and
test files don't count) blocks when the session added a module to it and it holds
more than when the session started, with a request to group related modules into
a subpackage. That holds whether or not the package was already over the limit,
and a module counts as the session's when it is new since the session started,
however it was written, including through the shell. Renaming, moving or
splitting modules out of a crowded package passes, since it doesn't grow it.

## Configuring devgate

Settings live in your own `~/.claude/dev-standards.toml`, never in a repository,
so a repo you clone can't turn its gate off. The file holds one table per repo,
keyed by its path (absolute or `~/…`), and one sub-table per hook. A repo's
settings also apply to its worktrees; a table keyed by the worktree's own path
overrides them key by key. devgate reads only its own `devgate` sub-tables, and
ignores any `.claude/devgate.toml` inside a repo. A mistake in another repo's
table doesn't affect this one, but a TOML syntax error anywhere in the file
turns devgate off in every repo until it is fixed; the error goes to stderr.

```toml
["~/Documents/Repos/my-app".devgate]
enabled = true            # false turns the gate off for this repo
review_threshold = 200    # unreviewed added lines before diff-reviewer is required
review_expiry = 3600      # seconds before a review that never reported counts as abandoned
review_suffixes = ['.py', '.ts', '.md']   # files whose added lines count; Markdown is out by default
max_lines = 400           # file-size limit for code files
size_growth = 20          # lines an already-oversized file may grow before it joins the split backlog
max_modules = 15         # code modules a package may hold before a new one blocks
size_exempt = ['legacy/*']   # globs the size and module limits skip; replaces the default (test files, Markdown)
extra_banned = ['\bTicket-\d+\b']   # more comment patterns to reject

[["~/Documents/Repos/my-app".devgate.checks]]   # replaces detection
name = "lint"
cmd = "npx eslint {files}"   # {files}: the changed files ending in `suffixes`; {py}: the changed Python files
suffixes = ['.ts', '.tsx']   # runs only when one of these changed; absent means any change it would see
filtered = true              # keep only failure lines that name a changed file

["~/Documents/Repos/analytics".askfirst]
allowed_secrets = [".env"]   # askfirst lets these files through; see the README
enabled = true               # false turns askfirst off for this repo
```

askfirst asks before an edit tool or shell command that names this file, so
Claude doesn't casually switch the gate off or allow itself a secret. A script
can still write it; the README's [Turning it off](../README.md#turning-it-off)
shows how to lock the file.
