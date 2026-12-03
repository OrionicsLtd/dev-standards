---
name: docs-maintenance
description: >-
  Keep specs, design docs, plans and READMEs true as the code changes. Use
  whenever a change alters behaviour a doc describes; when building from,
  finishing, superseding or abandoning a spec or plan; when adding, moving or
  tidying docs; and before relying on a spec to understand code. Covers the specs
  index, one doc per area amended in place (merging older per-change ones),
  status and supersede markers, folding deviations back into the spec,
  and checking a doc against the code before trusting it.
---

# Docs maintenance

A doc that disagrees with the code is worse than none: the next reader trusts it.
Keep one source of truth per fact, and change it in the same commit as the code.
Rewriting a doc keeps its names, numbers, commands and caveats; never replace an
unsupported claim with an invented one.

## One index

- Every spec and design doc is listed in one index (e.g. `docs/specs/README.md`)
  with a one-line description and its status. A doc goes into the index in the
  change that adds it; a doc missing from the index is a bug.
- The index carries nothing that needs hand-dating ("Updated on …"); git has it.

## One spec per area

A reader looking up how something works should find it in one place, however
many changes built it. Specs are organised by area of the system, named for the
area, and kept current:

- A change to an area edits that area's spec: it adds the new requirements and
  rewrites the ones it changes, with their tests. Never a new spec that
  changes, extends or builds on another, and never a "Changed by" banner on the
  older one. The diff of the spec is the record of the change; git keeps the
  history.
- A requirement not yet built is marked *(not built)*, and the change that
  builds it removes the mark. A spec holding both built and marked requirements
  is `partly built`.
- When an area spec covers parts a reader would look up separately, split it by
  part, each with its own index row.
- A spec for work that changes no behaviour is the exception (see
  `spec-writing`): once built, it goes like a plan (see below).

## Status at the top, in one form

Each spec opens with its status in the same form across the repo. Match the
repo's convention; if it has none, propose this frontmatter to the user before
adopting it:

```yaml
---
status: draft | specced | partly built | built | superseded | abandoned
description: One line, the same text the index shows.
superseded_by: docs/specs/new-spec.md      # only when superseded
code: [src/pkg/module.py, src/pkg/cli.py]   # what implements it
verified: abc1234                           # commit it was last checked against the code
---
```

When work lands, update the status and the index row together.

## Keep the spec true while building

- When the implementation deviates, change the requirement itself, not an "as
  built" note on top. History lives in git.
- A plan (build order, phases, task lists) is scaffolding. Once the work is built,
  fold any design change into the spec, then delete the plan or mark it done. Two
  docs must never both claim to be the truth about the same behaviour.
- No live state in specs: dated figures, balances and "as of" tables go stale.
  They belong in generated output or the command that produces them.

## Superseding and retiring

- Supersede only when a redesign replaces an area's spec as a whole; anything
  less edits it in place.
- When a new spec replaces an old one, mark the old one `superseded` with a
  pointer to the new, and say in the new one what it replaces. Repoint links that
  cite the old spec for current behaviour.
- Keep a superseded or abandoned spec while other docs link to it; delete it once
  nothing does — git keeps it.

## Specs written per change

Where a repo's specs record each change in its own file, stop adding to them
and merge them as you go rather than rewriting them all at once:

- Before changing an area such specs cover, merge them into one area spec:
  each requirement as it holds now, with its tests, checked against the code
  where the specs disagree (see "Before trusting a doc"). Delete the merged
  files and repoint their links. Suggest the merge as its own commit, ahead of
  the change's, so the change's diff stays readable.
- Find the groups by their links:
  `grep -rnE 'Changes|Extends|Builds on|Changed by' docs/specs`.
- When a spec is next touched, fold its "as built" or "deviations" sections
  into the requirements they qualify.

## Before trusting a doc

- Check whether the code it describes changed since it was last verified:
  `git log --oneline <verified commit>.. -- <code paths>`. If it did, read the code
  before relying on the doc, and fix whichever is wrong.
- When `diff-reviewer`'s spec coverage or your own check confirms a spec matches
  the code, update `verified`.

## Other docs

READMEs, CLAUDE.md files, skills, prompts and command help describe behaviour
too. When a change renames or alters something, grep for the old name across them
and update each in the same change. A doc's claim about a command (flags,
output) should be checkable: run `--help` or the command on a fixture, and name
each one you couldn't run in your report's `Not verified:` line.

## Sweep

When asked to tidy docs, or before starting work in an area, compare:

- docs on disk against the index, and each status against `git log`;
- relative links against the files they point to;
- test names the specs list against `pytest --collect-only -q`;
- `code:` paths against the tree.

Report what disagrees and fix it in one change. Also report the groups of specs
that amend one another, but leave them: each is merged when its area is next
changed (see above).
