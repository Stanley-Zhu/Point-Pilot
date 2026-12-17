# Design decisions

Stanley's decisions about Point Pilot's design, and why. The `pr-reviewer` agent reads this
before raising design questions and doesn't reopen an entry without a new reason. Add an entry
when Stanley answers a design question; supersede an entry with a new one instead of deleting it.

Format: `YYYY-MM-DD: decision. Why.` (Older entries use `YYYY-MM`.)

- 2026-10: The ledger is append-only; a balance is the sum of an account's events, and undo
  writes a reversal. Why: auditable history, undo, and historical valuation.
- 2026-10: Single user for now, with no login and no `user_id`. Why: keeps Phase 1 small; the
  app runs on a private network.
- 2026-10: No bank or loyalty-program passwords are ever stored, and no screen-scraping. Why:
  no credential vault to breach; balances come from manual entry and, later, emails.
- 2026-11: Liquibase (run in Docker, formatted SQL changesets) replaced Alembic for schema
  changes; the drift test compares the models to the migrated schema with SQLAlchemy's
  inspector. Why: not recorded yet; Stanley to fill in.
- 2026-11: JSON fields are snake_case, matching the Python attribute names (the convention
  `/programs` and `/accounts` set). The web client adapts to it.
- 2026-12-12: Web lint, tests and build run as steps inside the required `tests` CI job.
  Why: the `tests` check is what protects main, and a separate job would not be required by
  the ruleset.
- 2026-12-12: The web app uses react-router's data mode (`createBrowserRouter`), with TanStack
  Query still doing all fetching. Why: route-level error elements keep the nav on screen when a
  page crashes, and ScrollRestoration handles scroll on navigation and Back/Forward.
- 2026-12-12: After a client-side navigation, focus moves to the page's `<h1>` (every page has
  one), not `<main>`. Why: screen readers announce a short heading clearly, whereas a focused
  `<main>` may be read as just "main landmark" or read in full.
- 2026-12-12: The dashboard shows no points total, only each account's points on its balance
  card. Why: points may not be combinable across programs, so a sum across them doesn't
  measure anything.
- 2026-12-12: Back and Forward also move focus to the page's `<h1>`, even though
  ScrollRestoration returns the viewport to the saved position. Why: every navigation is
  announced the same way, so screen-reader users always hear which page they are on.
- 2026-12-12: At most one active account per program; closed accounts don't count. Rejoining
  a program opens a new account that starts at 0, rather than reopening the closed one, whose
  history stays with it. Why: a rejoined membership is a fresh account at the program, and the
  closed account's ledger stays intact.
- 2026-12-13: The API is served under /api/v1, including /health and the docs. Why: API paths
  stay apart from web page routes wherever the app is hosted, even under a subpath such as
  host/pointpilot/; one dev-proxy rule covers every API path; and the version lets a breaking
  change ship as /api/v2 alongside v1.
- 2026-12-13: An account counts toward the one-per-program limit unless it is closed (the index
  uses `status <> 'closed'`, not `= 'active'`). Why: grey-area statuses such as a future
  `suspended` should also block opening a new account; only closing an account frees the
  program.
- 2026-12-13: Accounts carry `opened_on`, the date opened at the program; existing accounts were
  backfilled with 2026-12-13. Why: event dates are bounded by when the account existed; backfill
  dates must be possible, which a "created in Point Pilot" timestamp would block.
- 2026-12-13: An event's `occurred_at` must fall between its account's `opened_on` and now + 1
  day, checked in the API (a shared function), not by a database trigger. Why: it's input
  validation with no race to guard against, a 422 naming the field is clearer, and every writer
  (routes, CSV import, email worker) is Python that can call the same check.
- 2026-12-13: A reversal's `occurred_at` is when the reversal was made, not the original event's
  time. Why: the original's date stays reachable through `reverses_event_id`, so nothing is lost,
  and the ledger records when the correction actually happened.
- 2026-12-13: Event lists are paginated: `{"events": [...], "next_cursor": ...}`, with a
  client-set page size (default 25, max 100) and keyset paging on (`occurred_at`, `id`). Why: CSV
  and email import will make histories long, adding an envelope later would break v1, and keyset
  pages don't shift when new events arrive.
- 2026-12-13: Undo reverses a whole operation (a single event, or every event of a transfer;
  later a snapshot with its adjust) in one transaction, or nothing. Why: undoing one side of a
  multi-event operation leaves the ledger inconsistent.
- 2026-12-13: Every ledger event is built and checked by `_build_event()` in app/ledger.py, which
  never adds or commits. Single events are added with `record_event()`; multi-event operations
  (transfers, undo) build every event first and add them together, so a failure adds nothing.
  Callers commit. Why: one place to enforce the rules, so no writer (routes,
  transfers, CSV import, email worker) can skip one; callers commit so multi-event operations
  are atomic.
- 2026-12-13: `_build_event()` (behind `record_event()`) checks every per-event ledger rule (kind,
  source, sign, transfer group, reversal target, points cap, dates) and raises `LedgerRuleError`; the existing database CHECKs
  stay (see the CHECK constraints entry below). Why: writers that add many events and commit once (CSV import, email worker) get
  a per-event error instead of an unattributable failure at commit, and the rules live in one
  place. The Pydantic schema keeps its points cap and occurred_at range as a backup for API
  input, sharing record_event's constants; record_event stays the authority.
- 2026-12-13: `_build_event()` (behind `record_event()`) validates its argument types with a
  strict internal Pydantic model (`LedgerEventFields` in app/ledger.py) before the ledger rules. Why: one source of truth
  for types, and a caller like CSV import gets every bad field in a row at once.
- 2026-12-13: Event lists stay ordered by `occurred_at`; backdated imports landing behind a
  client's cursor are left until a need arises (e.g. an insertion-ordered feed for sync or email
  review).
- 2026-12-13: The existing CHECK constraints stay; no new ones are added as a backup for API
  rules. Only rules whose violation would break the schema (types, NOT NULL, keys, uniqueness,
  values the driver can't read) belong in the database; every other rule lives in app/ledger.py
  (`_build_event()`, and operation rules such as `record_transfer()`'s). Why: CHECKs only see one row, and duplicating every rule in SQL grows harder
  to keep in step as rules multiply.
- 2026-12-13: Transfers are allowed only between two active accounts on different programs, and
  the source balance must cover points_out (checked with the source row locked). Why: a transfer
  can't move points the account doesn't have, closed accounts can't transfer, and a same-program
  transfer moves nothing.
- 2026-12-13: Transfer ratios live in `transfer_ratios`, one current ratio per program pair,
  editable through the API; a transfer's points_in must equal
  floor(points_out × ratio × (1 + bonus_percent/100)), with an optional bonus_percent. A pair
  with no ratio can't transfer. Why: catches mistyped amounts; past transfers keep their
  recorded amounts, so editing a ratio never rewrites history; the bonus field lets transfer
  bonuses be recorded exactly.
- 2026-12-15: Undoing a snapshot's reconciliation adjust reverses only the adjust; the snapshot
  stays, and the API reports `adjust_reversed: true` on it. This supersedes the "later a
  snapshot with its adjust" part of the 2026-12-13 undo entry. Why: a snapshot records what the
  program reported, which stays true after a correction is undone, and the flag lets the UI and
  later reconciliation alerts see that the ledger and that snapshot disagree again.
- 2026-12-15: Snapshot `external_ref` has no uniqueness rule yet; add one (likely
  `(account_id, source, external_ref)`) before Phase 1b email ingestion. Why: manual snapshots
  don't need it, and the right key depends on how the email worker dedupes.
- 2026-12-16: CSV import, and any other bulk event entry, is a future enhancement, not part of
  Phase 1a. Why: most of Stanley's programs offer no clean points-activity export, and opening
  balances entered once (as adjusts or snapshots) plus Gmail ingestion cover the Phase 1 goal.
- 2026-12-16: A write dated behind an account's latest snapshot is held in a review queue (202)
  instead of written or rejected: a snapshot older than the latest one, and a manual event or
  transfer dated at or before the latest snapshot on any account it touches. Stanley resolves
  each on its own Review screen. Why: the snapshot already counted (or closed) that period, so
  writing it straight away double-counts or rewrites history, and only he knows which applies.
- 2026-12-16: Resolutions: an older snapshot is `adjust` (store it; +gap at its date, −gap at the
  next later snapshot, so history is corrected and the current balance is unchanged), `history`
  (store the snapshot only) or `dismiss`; a backdated event or transfer is `missing` (record as
  asked; balances change), `already_counted` (record it plus an offsetting adjust at the first
  snapshot at or after its date on each account that counted it; current balance unchanged) or
  `dismiss`. Everything one resolution writes is one undoable operation. Why: the three cases
  Stanley sees in practice: a gap in history, a record worth keeping, or a mistake.
- 2026-12-16: Offsets and −gap adjusts land at the first later snapshot, even one logged as
  `history` or whose adjust was undone. Why: a `history` snapshot is still a correct point in
  time, and the rule stays simple to explain.
- 2026-12-16: The hold-for-review check must not be skippable: make the `submit_*` functions the
  only public write API (the `record_*` functions private) in a follow-up PR, before Phase 1b.
  Why: a CSV importer or email worker calling `record_event` directly would double-count behind
  a snapshot.
- 2026-12-17: Once every event of a review item's current resolution is undone, the item goes
  back to Pending and can be decided again; earlier resolutions stay as history. Resolutions
  that wrote no events (`dismiss`, `history`, a zero-gap `adjust`) stay final, and a snapshot
  item reuses its stored snapshot and can no longer be dismissed. The database keeps one current
  resolution per item through a supersedes chain (changeset 010). Why: a wrong choice can be
  fixed without retyping the request, which is the error-prone step the queue exists to avoid.
