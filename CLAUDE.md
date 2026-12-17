# CLAUDE.md

Point Pilot is a personal travel-points tracker. See README.md for the stack, repo layout,
database roles, setup and the API table. Do not duplicate them here; keep README current instead.

## Conventions

- JSON fields are snake_case, the same as the Python attribute names.
- One router per resource in `api/app/routes/`, with a module docstring saying what it covers.
- Pydantic schemas (`app/schemas/`) are separate from SQLAlchemy models (`app/models/`).
  Read schemas use `from_attributes=True`; routes return them via `model_validate`.
- Enum-like fields are `Literal` types that mirror a CHECK constraint, with a
  `# Mirrors ck_<table>_<name>.` comment.
- Routes commit their own work. On `IntegrityError`, roll back, then translate only the
  expected constraint (matched by `orig.diag.constraint_name`) into an HTTP error; re-raise
  anything else. Let the database decide (unique, FK) rather than checking first.
- 404 for an unknown id in the URL; 422 for a bad value in the body.
- Comments explain *why*, not what.
- The ledger is append-only: never UPDATE or DELETE `ledger_events`. Undo writes a reversal
  event. The `pointpilot_admin` role has no grant to do otherwise.
  One exception: a Liquibase changeset (run as `pointpilot_owner`) may backfill a column it
  adds in the same changeset, as 010 does; it never changes an existing value.
- Every schema change is a new Liquibase SQL changeset in `api/db/changelog/changes/`
  (numbered, with a rollback, included from the master) AND the matching model change.
  `tests/test_schema_drift.py` fails if the two disagree. Never edit an applied changeset.

## Tests

From `api/` with the venv active: `pytest`. The test DB must be migrated first (README step 3).
Tests run against real Postgres as `pointpilot_admin`; each test's work is rolled back.
API tests use TestClient with small `create...` helpers, one behavior per test, descriptive
names, and blank lines between arrange, act and assert.
Web tests run from `web/` with `npm test` (Vitest); CI runs them in the `tests` job too.

What to test, in this order:
1. Critical behavior: points math, ledger invariants, constraints, and the status codes and
   shapes the web relies on.
2. Edge cases: bounds, empty input, unknown ids, closed accounts, negative balances.
3. Then look for gaps, and add a test only where a real bug could hide.

Don't test trivial behavior: framework or library code, constants, plain getters, shapes the
type checker already enforces, or a mock returning what the test just gave it.

## Required workflow for every feature

The main session acts as orchestrator: it owns pushing, the PR and the merge. The coding
subagent creates the feature branch and commits to it. Subagents never push, open PRs or
switch to another branch. Work on one feature branch at a time: a coding agent does not start
another feature branch while one is open and unmerged, unless Stanley directs it.

1. The coding subagent creates a new `feature/<name>` branch from `main` before its first
   commit, and works only on that branch. Local work is never pushed by a subagent.
2. The coding subagent implements the change, with tests, and commits it on the feature
   branch: `feature-coder` (`.claude/agents/feature-coder.md`) for API (`api/`) work,
   `ui-coder` (`.claude/agents/ui-coder.md`) for web (`web/`) work. For a change spanning
   both, on the same branch: `feature-coder` does the `api/` part and commits, then `ui-coder`
   does the `web/` part and commits; `pr-reviewer` reviews the combined diff. (Or the
   orchestrator splits it into two PRs, API first.) When `feature-coder` changes an API
   request or response shape, it also updates the TypeScript mirrors in `web/src/api/*.ts`
   and the sample data so the contract stays in step; screens and components stay with
   `ui-coder`.
3. The `pr-reviewer` subagent (`.claude/agents/pr-reviewer.md`), which did not write the code,
   reviews the diff against `main` and reports findings as BLOCKER, SHOULD-FIX or NIT. It also
   challenges the system design behind the change and reports those as DESIGN QUESTION.
4. The orchestrator sends each review finding to the coding subagent that owns its path,
   which fixes all blockers and should-fixes.
5. The orchestrator pushes the branch and opens a PR to `main` describing the change, the
   tests, the review outcome and known follow-ups. Design questions go in their own section
   and are reported to Stanley; the orchestrator does not change the design to answer them
   without his decision. When Stanley answers one, record the decision and its reason in
   `DECISIONS.md` (through a PR, like any other change).
6. The orchestrator squash-merges only after the `tests` CI check passes.

Never push directly to `main`.

## Shared Claude Code setup

`CLAUDE.md`, `.claude/agents/` and `.claude/settings.json` are the single source of truth for
both local and cloud sessions. A same-named copy in `~/.claude/agents/` is shadowed by the
project one and silently ignored, so it only causes confusion; don't keep one. Change these
files only through PRs, and `git pull` `main` before starting a local session.
Machine-specific overrides go in `.claude/settings.local.json`, which is gitignored.
The deny rules in `.claude/settings.json` only reduce accidents and are easy to get around;
the GitHub ruleset requiring the `tests` check is what actually protects `main`.
