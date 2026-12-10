<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/orionics-lockupA-paper-blue-on-ink.png">
    <img src="assets/orionics-lockupA-ink-blue.png" alt="Orionics" width="320">
  </picture>
</p>

<h1 align="center">dev-standards</h1>

<p align="center">
  The coding standards we use at Orionics, packaged for
  <a href="https://claude.com/claude-code">Claude Code</a>: skills that tell Claude
  how to work, and hooks that check the result.
</p>

---

When an agent writes most of the code, it's easy to end up with dark code: code
that works, but that nobody has ever understood. A one-shot prompt gets away with
that on a small project, but not on a large codebase.

We keep it in check with three parts: the code, the tests, and the spec. Delete any
one of them, and you should be able to regenerate it from the other two. That isn't
always strictly true, but aiming for it is what makes the tests and specs good
enough to matter.

Small files and clear specs also help the next session: an agent
can go straight to the module it needs instead of reading half the repo, so it
should need less context and fewer tokens.

This repo pushes agents toward these standards, and its hooks-check the parts a
script can check:

- **Ask, don't guess.** When a request could go more than one way, Claude asks or
  checks instead of picking a plausible answer.
- **Readable code.** Clear names, type hints and docstrings, small focused modules,
  logic in pure functions with I/O at the edges, comments that give the reason
  rather than repeat the code, and reuse before writing something new.
- **Specs and tests.** Specs are numbered requirements, each with an acceptance test
  written before the code. Unit tests cover the pure logic; integration tests go
  through the real entry point.
- **Docs that match the code.** Docs and specs are updated along with the code
  they describe.
- **Careful dependencies.** A dependency changes only when it must, and a new
  package is checked for typosquats first.
- **Checks before "done".** When Claude ends a turn, a hook runs the repo's checks
  (found automatically for Python, JS/TS, Go, Rust, Solidity and shell; anything
  else lists its commands in `~/.claude/dev-standards.toml`). It blocks a change that pushes a file
  past 400 lines or a package past 15 modules, unexplained `noqa`s, secrets,
  planning notes in comments, and a report without a `Not verified:` line. 200 or
  more new lines of code or config go to a reviewer agent that sees the diff
  without the session's context.
- **Ask before damage.** Claude asks you first before it deletes files, changes
  git state (`add` except `git add -N`, `commit`, `push`, `reset` and the
  like), writes to GitHub or GitLab, or touches a likely secret file such as
  `.env`, however the command is wrapped.

It installs as one plugin: 9 skills, 2 reviewer agents and the hooks.

## How it works

```mermaid
flowchart TD
    A([Request]) --> B[Clarify]
    B --> C[Spec]
    B -- small task --> D
    C -- review --> SR[[spec-reviewer]]
    SR -- gaps --> C
    SR -- ok --> D[Code and tests]
    D -- end of turn --> G{{devgate}}
    G -- fails --> D
    G -- 200+ lines --> R[[diff-reviewer]]
    R -- findings --> D
    G -- passes --> E([Report])
```

Clarify follows `clarify-first`, Spec follows `spec-writing`, and Code and tests
follow `coding-standards` and `testing`. Each layer is enforced differently:

| Layer | How it works | Can Claude skip it? |
| --- | --- | --- |
| Skills | Load when a task matches and guide how Claude works. | Yes, which is why the other two layers exist. |
| Reviewer agents | Read the spec or diff without the session's context, so they don't share its assumptions. | `spec-writing` calls `spec-reviewer`; devgate requires `diff-reviewer` once 200 lines of code are unreviewed. |
| Hooks | devgate runs the repo's checks and rules when Claude tries to end a turn. The context hooks guard large file reads. askfirst makes Claude ask before a call that could do damage. | Not silently. After three blocks in a row devgate lets the turn end and lists what is still open, and a repo can turn it off (see below). askfirst has no switch short of disabling the plugin. |

## Install

```text
/plugin marketplace add OrionicsLtd/dev-standards
/plugin install dev-standards@orionics
```

Start a new session afterwards. The hooks need `python3` 3.12 or newer, and the
plugin's skill and agent descriptions add about 1.8k tokens to every session.

We recommend copying [`CLAUDE.md`](CLAUDE.md) to `~/.claude/CLAUDE.md`, or merging
it into yours. It's the working agreement behind the rest: what "done" means and
what the final report contains. The gate's style-rules message and the
`coding-standards` skill point to it, and plugins can't ship one.

To copy files instead of using the plugin, see [docs/install.md](docs/install.md).

### Recommended: rtk

[rtk](https://github.com/rtk-ai/rtk) filters the output of shell commands (test
runs, `git`, linters, searches) before it reaches Claude, which keeps the context
window small. Nothing here depends on it.

```bash
brew install rtk
rtk init -g --hook-only --auto-patch
```

[docs/install.md](docs/install.md#recommended-rtk) explains the flags and how to
get back output rtk filtered out.

## What it looks like

This is the gate's actual reply to a session that left a planning note in a code
comment:

```text
Fix these before finishing:

Style rules (see CLAUDE.md):
src/export.py:6: comment wording `Phase 2: switch to streaming once the new writer lands`
```

Claude fixes the comment and tries again. After three blocks in a row the gate
lets the turn end and lists what's still open.

Some prompts to try:

| Prompt | What Claude does |
| --- | --- |
| `Add caching to the API.` | Asks which endpoints to cache and how entries expire before writing code. |
| `Write a spec for adding a --dry-run flag to the export command.` | Writes numbered requirements, each with an acceptance test, and has `spec-reviewer` check them before any test is written. |
| `This test is failing, here's the traceback.` | Reproduces the failure with a test first, then fixes the cause. |
| `Upgrade requests to get rid of the warning in CI.` | Makes the smallest change that clears it and leaves the rest of the lock file alone. |
| `Is anything here affected by this week's Node.js security release?` | Checks what the repo and the machine actually run against live advisory data. |

## What's inside

| Skill | What it makes Claude do |
| --- | --- |
| [`clarify-first`](skills/clarify-first/SKILL.md) | Ask or check instead of guessing when a task could go more than one way. |
| [`coding-standards`](skills/coding-standards/SKILL.md) | Keep changes small, typed and in the style around them, with logic in pure functions and I/O at the edges. |
| [`testing`](skills/testing/SKILL.md) | Unit-test the pure core, integration-test through the real entry point, and reproduce a bug with a failing test before fixing it. |
| [`spec-writing`](skills/spec-writing/SKILL.md) | Write specs as numbered requirements, each with an acceptance test written before the code. |
| [`docs-maintenance`](skills/docs-maintenance/SKILL.md) | Keep specs and docs true to the code as it changes. |
| [`dependency-safety`](skills/dependency-safety/SKILL.md) | Touch a dependency only when it has to, and check a new package isn't a typosquat. |
| [`security-advisories`](skills/security-advisories/SKILL.md) | Check CVEs and security news against what you actually run, using free sources such as OSV, GHSA and NVD. Needs [`osv-scanner`](https://github.com/google/osv-scanner). |
| [`lean-context`](skills/lean-context/SKILL.md) | Search before reading, read only the slices it needs, and write a handoff when a long session should move to a new one. |
| [`writing-claude-md`](skills/writing-claude-md/SKILL.md) | Decide whether a rule belongs in CLAUDE.md, a hook or a setting, and keep those files short. |

The quality gate is two agents and three sets of hooks:

- [`diff-reviewer`](agents/diff-reviewer.md) reviews the uncommitted diff against
  the request and any spec, and proposes how to split it into commits. It runs on
  Haiku, so reviews stay cheap.
- [`spec-reviewer`](agents/spec-reviewer.md) reviews a spec against the code it
  will change, before anything is built.
- [`devgate`](hooks/devgate) is the end-of-turn hook described at the top.
- [`context`](hooks/context) hooks stop whole reads of large files and, past 300k
  tokens, suggest a fresh session when a new task starts.
- [`askfirst`](hooks/askfirst) makes Claude ask before it deletes files, changes
  git state, writes to GitHub or GitLab, or touches a likely secret file. It
  reads each command the way the shell would, so `bash -c`, `sudo`, `xargs` and
  absolute paths don't get around it.

[docs/skills.md](docs/skills.md) says more about each skill.
[docs/quality-gate.md](docs/quality-gate.md) explains what the reviewers check,
how devgate decides, and how to configure it.

## Turning it off

Once installed, the hooks run in every repo. devgate judges only lines the session
itself wrote, but after a turn that changed code it runs the repo's checks, and
a test check runs the whole suite. To turn it off for one repo, add a table for that
repo to your own `~/.claude/dev-standards.toml`:

```toml
["~/Documents/Repos/my-app".devgate]
enabled = false
```

The file is yours, not the repo's, so a cloned repo can't switch anything off.
[docs/quality-gate.md](docs/quality-gate.md#configuring-devgate) lists every
setting. To turn off the whole plugin, run
`claude plugin disable dev-standards@orionics`.

askfirst has no switch short of disabling the plugin. The one thing it lets you
change is which secret files it lets through, listed by exact path for each repo:

```toml
["~/Documents/Repos/analytics".askfirst]
allowed_secrets = [".env"]
```

After that, Claude can read or pass `~/Documents/Repos/analytics/.env` without
asking, but only when it names that exact file. A relative `.env` counts from the
session's directory, or after a leading `cd` to an absolute or `~/` path.
Deleting or staging it still asks, and so does any edit of `dev-standards.toml`
that Claude's edit tools or a shell command name.

A script that writes the file gets past that check. To stop any tool changing
the file, set the system immutable flag on macOS:

```bash
sudo chflags schg ~/.claude/dev-standards.toml
```

Writing it, renaming another file over it and deleting it then fail, and
clearing the flag needs sudo, which asks for your password. To edit the file
yourself, run `sudo chflags noschg ~/.claude/dev-standards.toml`, edit, and set
the flag again. The user flag `uchg` blocks the same writes, but Claude can
clear it without a password. Either flag protects the file, not its path:
moving `~/.claude` aside and creating a new one puts an unlocked file in its
place. Nor does it stop anyone disabling the plugin.

## License

[MIT](LICENSE) © Orionics Ltd
