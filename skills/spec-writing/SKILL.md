---
name: spec-writing
description: >-
  Write a specification or design doc before building a feature, refactor or
  pipeline change. Use whenever asked to write, draft or plan a spec, design doc
  or implementation plan, or before starting work large enough to need one
  (several modules, a new command or stage, a data-format change). A spec here
  is testable: numbered requirements, each with an acceptance test that is
  written before the implementation, the domain rules and data sources the
  change depends on, and the wiring and docs it must touch.
---

# Spec writing

A spec exists so that "done" can be checked. Every requirement must be one a test
or a command can confirm; anything that can't be checked is a note, not a
requirement. Put it where the repo keeps specs (e.g. `docs/specs/`), match their
existing format if one exists, open it with the repo's status header, and add it
to the specs index (see `docs-maintenance`). An implementation plan is a build
order within the spec, or a temporary companion folded back into it once built.

A spec describes an area of the system, not a change to it, so a later reader
finds how something works in one place. Before drafting, find the spec that
covers the area in the specs index. A change to that area edits its spec in
place, as `docs-maintenance` describes; only a new area gets a new spec, named
for the area, not for the change. The exception is work that changes no
behaviour (a move, a rename, a cleanup): its spec describes the change, is
named for it, and goes once built, like a plan.

## Before drafting

Grill the user first. Ask one question at a time, each with a recommendation
and what it rests on (see `clarify-first`), until the goal, the non-goals and
the edge-case categories are settled. Skip what the request, an earlier answer
or the code already settles, and stop once you can predict the answers. Record
each answer under Decisions as you go; anything still unsettled goes under Open
questions. If no one can answer, follow `clarify-first` on a user who can't be
reached.

If the request holds capabilities that can each be tested on their own, agree
with the user which spec each one goes into and the order to build them in
before drafting.

## Structure

1. **Goal** — the problem, in two or three sentences, and who it is for.
2. **Non-goals** — what this deliberately does not do. Prevents scope creep and
   tells the reviewer what not to flag.
3. **Interface** — signatures, CLI commands and flags, file and data shapes,
   config keys. Concrete enough to write tests against. Design the operations
   and their laws first (what composes with what, what must always hold), then
   the types.
4. **Requirements** — numbered `R1`, `R2`, … Each is one observable behaviour:
   "given X, the command does Y". Include the failure behaviour, not just the
   happy path. State the rule, not the user's examples of it: the examples
   become test cases, and the requirement says what holds for every input of
   that kind (see `clarify-first`). A requirement not yet built carries the
   *(not built)* mark (see `docs-maintenance`).
5. **Acceptance tests** — for each requirement, the test that proves it: input,
   expected output, the test's name and its level (unit, or integration
   when the requirement changes what an entry point accepts or does). Work
   expected values out independently of the code (the arithmetic, or a
   hand-checked example). Unless the user's examples are the full list (see
   `clarify-first`), include cases beyond them, marked as in Edge cases, so an
   implementation that hard-codes the examples fails. Add **properties** where
   they exist (round-trip, idempotence, ordering, conservation, "never more than
   N") — they become property-based tests. Every acceptance test must run
   offline and free: mock or record any paid model or API call. The rules for
   good tests are in `testing`.
6. **Edge cases** — empty, missing, duplicate, boundary, malformed, concurrent
   (including parallel agents or workers writing the same files). Each one either
   maps to a requirement or is explicitly out of scope. Unless the user's
   examples are the full list (see `clarify-first`), the cases they named are a
   sample of their category: list the rest of it, marking each case *(user)* or
   *(added)*, so reviewing the spec is also the user's chance to drop additions.
7. **Data and domain** — whichever of these the change depends on:
   - *Domain rules*: each limit, formula, threshold or external fact, with its
     source, the requirements that apply it, every code path that must apply
     it, and a worked example. A rule is usually missed in the second place it
     applies.
   - *Sources*: where each input comes from (command, API, file), who maintains
     it (committed, gitignored, hand-kept), its limits (pagination, rate limits,
     freshness), and the recorded fixture tests use instead.
   - *Numbers*: units, rounding, decimal or float, time zone, which day's rate.
   - *Compatibility*: for a data-format change, whether files and caches the
     old code wrote still read, get migrated, or get rejected with a clear
     message — a requirement, tested on an old-format fixture — and how to
     roll back: whether the old code reads what the new code writes, and what
     to do with those files if it doesn't.
   - *Determinism boundary*: when a skill, agent or prompt presents figures, the
     command that produces each one. The model selects, quotes and judges; it
     never computes.
8. **Wiring** — every entry point that must reach the new behaviour (CLI,
   registry, orchestrator, config) and every doc, skill, prompt or README that
   describes the area and must change with it, the specs index included. This
   list is what the reviewer checks the diff against.
9. **Decisions** — each question settled while drafting: the decision, who
   settled it (the user, the code, or a default you took and stated), and what
   it rests on — the evidence for a fact (a path and symbol, a command to
   re-run, a doc) or the trade-off for a choice. A decision resting on a
   premise no one checked says so. A decision stays in the spec as long as the
   design it explains does.
10. **Open questions** — decisions the user must make. Resolve them before
    implementing (see `clarify-first`).

## Building from a spec

1. Have the spec reviewed: run `spec-reviewer` with the user's request and the
   spec path, plus, for a spec being amended, the requirements added or
   changed, and wait for its result. Resolve its high and med findings and the
   open questions before writing tests; take its contrived findings and
   unconfirmed risks to the user rather than into new requirements. Re-review
   once when its verdict asks, passing the earlier findings.
2. Write the acceptance tests first — unit by unit when the spec has several —
   run them and see each fail for the right reason before writing the code it
   covers. List that failing run among the commands in the report.
3. Implement until they pass; add tests for edge cases found on the way.
4. Walk the Wiring list; exercise the change through its real entry point at no
   cost (dry run, fixtures, recorded responses — never a paid call).
5. Run `diff-reviewer` with the spec path and the requirements this change
   builds; it maps each one to code.
6. If the implementation had to deviate, fold it back into the spec in the same
   change, and clear the *(not built)* marks on what was built, as
   `docs-maintenance` describes.

Requirement ids live in the spec only. Code, comments and test names describe
behaviour (`test_merge_keeps_newest_entry`), never `R3` or the spec section.
