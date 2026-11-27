<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/orionics-lockupA-paper-blue-on-ink.png">
    <img src="assets/orionics-lockupA-ink-blue.png" alt="Orionics" width="320">
  </picture>
</p>

<h1 align="center">dev-standards</h1>

<p align="center">
  Skills, reviewers and a quality gate for <a href="https://claude.com/claude-code">Claude Code</a>,
  for codebases that have to last.
</p>

---

One-shot prompts work fine on a small repo. On a codebase you'll still be working
on next year, every shortcut stays behind: a guess where a question was needed, a
test that can't fail, a doc that no longer matches the code, a third copy of the
same helper. They pile up, and every later change gets slower and riskier, for
Claude as much as for you.

dev-standards is how we hold the line at Orionics. It installs as one plugin:

- **9 skills** that load when a task calls for them: ask before guessing, write
  testable specs, test the pure core, keep dependencies, docs and context lean.
- **2 reviewer agents** that read a diff or a spec cold, without the session's
  context.
- **A quality gate** that won't let Claude call a change done while your repo's
  lint, type checks or tests fail, a large change is unreviewed, or the report
  doesn't say what wasn't verified.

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

## What it looks like

This is the gate's actual reply to a session that left a planning note in a code
comment:

```text
Fix these before finishing:

Style rules (see CLAUDE.md):
src/export.py:6: comment wording `Phase 2: switch to streaming once the new writer lands`
```

Claude fixes the comment and tries again. After three blocks in a row the gate
lets the turn end and lists what's still open, so it never traps a session.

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
| [`lean-context`](skills/lean-context/SKILL.md) | Search before reading, read only the slices it needs, and write a handoff before a long session drags. |
| [`writing-claude-md`](skills/writing-claude-md/SKILL.md) | Decide whether a rule belongs in CLAUDE.md, a hook or a setting, and keep those files short. |

The quality gate is two agents and two sets of hooks:

- [`diff-reviewer`](agents/diff-reviewer.md) reviews the uncommitted diff against
  the request and any spec. It runs on Haiku, so reviews stay cheap.
- [`spec-reviewer`](agents/spec-reviewer.md) reviews a spec against the code it
  will change, before anything is built.
- [`devgate`](hooks/devgate) runs at the end of each turn. It runs the repo's own
  checks and blocks secrets, unexplained `noqa`s, planning notes in comments,
  oversized files and unreviewed large changes.
- [`context`](hooks/context) hooks stop whole reads of large files and, past 300k
  tokens, suggest a fresh session when a new task starts.

[docs/skills.md](docs/skills.md) says more about each skill.
[docs/quality-gate.md](docs/quality-gate.md) explains what the reviewers check,
how devgate decides, and how to configure it.

## Turning it off

Once installed, the hooks run in every repo. devgate judges only lines the session
itself wrote, but after a turn that changed code it runs the repo's checks, and
pytest runs the whole suite. To turn it off for one repo, put `enabled = false` in that repo's `.claude/devgate.toml`.
To turn off the whole plugin, run `claude plugin disable dev-standards@orionics`.

## License

[MIT](LICENSE) © Orionics Ltd
