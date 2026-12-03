# Skills

Each skill is a directory with a `SKILL.md` file: YAML frontmatter giving its
`name` and `description`, followed by guidance in Markdown. Claude reads the
description to decide when a skill applies, then follows the guidance while it
works (see the [skills documentation](https://docs.claude.com/en/docs/claude-code/skills)).

| Skill | When it applies and what Claude does |
| --- | --- |
| [`clarify-first`](../skills/clarify-first/SKILL.md) | When a task is unclear or could reasonably go more than one way, Claude asks or checks instead of shipping a plausible guess. Each recommendation says what it rests on: evidence it checked, a premise it couldn't, or a choice that is yours to make. It also treats examples in a request as a sample of a wider category unless they are clearly the full list, and says so when a clear instruction looks like a bad idea. A vague "sounds good" doesn't settle a real choice, and a subagent or unattended run hands an open question back rather than assuming an answer. |
| [`coding-standards`](../skills/coding-standards/SKILL.md) | Whenever Claude writes or edits code, it keeps changes small, well named and type-hinted, matches the code around them, and puts logic in pure functions with I/O kept at the edges. It builds only what the requirement in hand needs, fixes a failing check rather than silencing it, and treats model output as untrusted input. |
| [`dependency-safety`](../skills/dependency-safety/SKILL.md) | When a change reaches `pyproject.toml`, a lock file or a Dockerfile, Claude touches a dependency only if it has to and keeps the change small enough to review. Before installing a new package, it checks that the package is maintained and is the one meant, not a typosquat. |
| [`docs-maintenance`](../skills/docs-maintenance/SKILL.md) | When a change alters behaviour that a doc describes, or a spec is finished or superseded, Claude keeps the docs true. Specs share one index and carry their status at the top. There is one spec per area of the system, which each change edits in place, and older specs written one per change are merged into area specs as their areas are touched. Deviations are folded back into the requirements, and a doc is checked against the code before anyone relies on it. A rewrite keeps the doc's names, numbers, commands and caveats, and never swaps an unsupported claim for an invented one. |
| [`lean-context`](../skills/lean-context/SKILL.md) | While exploring or debugging a codebase, Claude searches before it reads, opens only the parts of files it needs, and keeps its context window small. It briefs subagents with paths rather than pasted content and doesn't re-run a command on unchanged code. At a natural break in a long session, it writes a handoff and suggests a new session. |
| [`security-advisories`](../skills/security-advisories/SKILL.md) | When you ask about known vulnerabilities or a piece of security news, Claude checks it against what is actually in use and fixes it with the smallest upgrade that contains the fix. It works from free live sources such as OSV, GHSA, NVD, CISA's catalog of exploited vulnerabilities, EPSS and vendor release indexes. Its scans print a short summary and write the full report to a file. |
| [`spec-writing`](../skills/spec-writing/SKILL.md) | When you ask for a spec or design doc, or start work big enough to need one, Claude first asks the questions the spec depends on, one at a time, each with a recommendation and the evidence behind it, and records every answer and its basis under Decisions. A change to an existing area edits that area's spec rather than adding a new one. Every requirement is numbered and has an acceptance test written before the implementation. The spec also records the domain rules and data sources the change depends on, and the wiring and docs it touches. A data-format change says whether old files still read and how to roll back. |
| [`testing`](../skills/testing/SKILL.md) | When Claude writes, changes or reviews tests, unit tests cover the pure core and integration tests go through the real entry point, with fakes only at the I/O edge and nothing running against live services. When it fixes a bug, it first reproduces it with a failing test, then fixes the cause rather than the symptom. |
| [`writing-claude-md`](../skills/writing-claude-md/SKILL.md) | When you create, edit, trim or review a CLAUDE.md, AGENTS.md or `.claude/rules/` file, or say "from now on…", or the same correction comes up twice, Claude works out what belongs in each file rather than in a skill, hook or setting, and keeps the files short and current. |

## Prompts to try

Skills stay out of the way until a request matches one of them. To see one at
work, paste any of these prompts into a Claude Code session:

| Prompt | Skill | What Claude does |
| --- | --- | --- |
| `Add caching to the API.` | `clarify-first` | It asks about the parts of the scope it can't settle alone, such as which endpoints to cache and how entries are invalidated, and states the small assumptions it makes along the way. |
| `Write a spec for adding a --dry-run flag to the export command.` | `spec-writing` | It asks the questions the spec depends on, one at a time, then writes numbered requirements, gives each one an acceptance test, and has `spec-reviewer` check the spec before any test is written. |
| `Write tests for the retry logic in client.py.` | `testing` | It unit-tests the pure logic and adds an integration test through the real entry point, faking only the I/O edge (network, clock, randomness). |
| `This test is failing, here's the traceback.` | `testing` | It reproduces the failure with a test before touching the code, decides whether the test or the code is wrong, and fixes the cause rather than the symptom. |
| `Hand this off to a new session.` | `lean-context` | It writes the scope, decisions, status, next step, changed files and verification results to a file, so the next session starts from that rather than the old conversation. |
| `Upgrade requests to get rid of the warning in CI.` | `dependency-safety` | It makes the smallest change that clears the warning and leaves the rest of the lock file alone. |
| `Is anything here affected by this week's Node.js security release?` | `security-advisories` | It checks what the repository and the machine actually run against live advisory data, then proposes the smallest upgrade that contains the fix. |
| `From now on, always run make lint before committing.` | `writing-claude-md` | It works out whether the rule belongs in CLAUDE.md, a hook or a setting, and puts it there. |
