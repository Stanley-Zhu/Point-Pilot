# Point Pilot

A personal travel-points tracker. It treats every points balance you hold as one portfolio, then recommends the cheapest points-or-cash path for a trip.

- **Ledger, not balances.** Every earn, burn, transfer, expiration and correction is an append-only event. A balance is the sum of its account's events. Undo writes a reversal event instead of editing a row.
- **Code computes, Claude explains.** Code enumerates and scores every payment option in dollars saved and cents per point. Claude only ranks and explains them, and code validates its output.
- **No aggregator, no bank passwords.** You enter balances by hand at first. Later they're read from your own program emails (Gmail, read-only), and code verifies each figure before it reaches the ledger.

## Stack

| Layer | Tech |
| --- | --- |
| API | Python 3.12+, FastAPI, SQLAlchemy 2.0 (sync), pydantic-settings |
| Database | Postgres 16 (Docker), migrated by Liquibase (Docker) |
| Web | React 19, Vite, TypeScript, TanStack Query, React Router |
| Tests | pytest, run against a real Postgres test database; Vitest and Testing Library for the web |
| Tooling | pip + venv, setuptools |
| Planned | Redis 7 + RQ worker, Gmail API, Claude API (structured outputs), openapi-typescript client |

## Repo layout

```
api/                 FastAPI app (pip project)
  app/models/        SQLAlchemy tables and views
  app/schemas/       Pydantic request/response shapes
  app/routes/        One router per resource
  app/ledger.py      The ledger's write path (record_event, record_transfer, record_snapshot, reverse_operation) and its rules
  app/review_queue.py  Holds writes dated behind a snapshot for review, and resolves them through the ledger's write path
  app/pagination.py  Keyset cursors shared by the paginated lists
  db/changelog/      Liquibase changelog: one SQL changeset per schema change
  tests/             pytest suite, including a drift test (models vs. changelog)
web/                 React + Vite frontend
docker/              Postgres init script (roles and databases), Liquibase image
docker-compose.yml   Local Postgres, plus Liquibase on demand
.claude/             Shared Claude Code subagents and settings
CLAUDE.md            Conventions and feature workflow for Claude Code
DECISIONS.md         Design decisions and why, read by the PR reviewer
```

## Database roles

`docker/postgres-init.sql` creates two roles. The split keeps the ledger append-only at the database level.

| Role | Used by | Can do |
| --- | --- | --- |
| `pointpilot_owner` | Liquibase | Owns the schema and runs migrations |
| `pointpilot_admin` | The API | Reads and writes data; has no `UPDATE` or `DELETE` on `ledger_events` |

## Getting started

Requires Docker, Python 3.12+ and Node.js.

**1. Start Postgres and apply the migrations** (from the repo root)

```powershell
docker compose up -d
docker compose run --rm liquibase update
```

**2. Set up the API** (from `api/`)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env   # then fill in the database URLs
dev                      # runs uvicorn with reload on http://127.0.0.1:8000
```

Interactive API docs are at http://127.0.0.1:8000/api/v1/docs.

**3. Run the tests**

Migrate the test database first (from the repo root). This applies each pending changeset, rolls it back, and applies it again:

```powershell
docker compose run --rm liquibase update-testing-rollback --url=jdbc:postgresql://postgres:5432/pointpilot_test
```

Then, from `api/` with the venv active:

```powershell
pytest
```

**4. Run the web app** (from `web/`)

```powershell
npm install
npm run dev     # http://localhost:5173
```

The app has four pages: the dashboard at `/`, the program catalog at `/programs`, an account's ledger at `/accounts/{id}`, opened from its balance card, where you can add earn, burn, expire and adjust events and undo them, and the review queue at `/review` (the nav shows how many items are pending), where entries held for review (see [Review queue](#review-queue)) are explained and resolved, filtered by status. An event added on the ledger that the API holds says so, with a link to the queue. Undoing a review decision on the ledger puts its item back in the queue, where its card is marked "Back in the queue" and lists its earlier, undone decisions, ready to be decided again. The ledger and the review queue are read-only with sample data. The API serves everything under `/api/v1`, and the dev server forwards `/api/...` requests unchanged to the API at http://127.0.0.1:8000, so start the API first (step 2); the API needs no CORS setup. The API docs open from the app too, at `/api/v1/docs`. Because page paths never start with `/api/`, refreshing `/programs` loads the app, not JSON. `VITE_API_URL` points the web app at the API's origin instead (such as `http://127.0.0.1:8000`, without `/api/v1`; the app adds it), but that only works once the API allows CORS, which isn't set up yet; without it the browser blocks the request and the page shows its error state. To see the app with no API at all, use the built-in sample data:

```powershell
$env:VITE_USE_SAMPLE = "true"; npm run dev
Remove-Item Env:VITE_USE_SAMPLE   # afterwards, so later runs use the API again
```

Lint, test (Vitest, runs once) and build. The `tests` CI check runs the same three, plus the API tests, on every PR:

```powershell
npm run lint
npm test
npm run build
```

## API

Every path is under `/api/v1`, including `/health` and the docs; nothing is served at the root.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/health` | Smoke check; doesn't touch the database |
| `GET /api/v1/programs` | List the program catalog |
| `POST /api/v1/programs` | Add a program (409 if the name already exists) |
| `DELETE /api/v1/programs/{id}` | Delete a program that has no accounts or transfer ratios (409 otherwise) |
| `POST /api/v1/accounts` | Add a loyalty account to a program, with `opened_on`, the date it opened at the program (defaults to today in UTC; 422 if before 1970 or later than tomorrow in UTC, so it is today somewhere; 409 if the program already has an open account, i.e. one that isn't closed) |
| `GET /api/v1/accounts` | List every account, closed ones included, ordered by id |
| `GET /api/v1/accounts/{id}` | One account's details (404 if it does not exist) |
| `POST /api/v1/accounts/{id}/events` | Record a manual `earn`, `burn`, `expire` or `adjust` event; points must be positive for earn, negative for burn and expire, and non-zero for adjust. Returns 201 with the event, or **202** with a review item if `occurred_at` is at or before the account's latest snapshot's `balance_as_of` (see [Review queue](#review-queue)) (404 if the account does not exist, 422 for a bad kind or sign, points beyond ±10^12, or `occurred_at` before the account's `opened_on` began in any time zone (midnight UTC+14) or more than a day ahead) |
| `GET /api/v1/accounts/{id}/events` | One page of the account's ledger events, newest `occurred_at` first: `{"events": [...], "next_cursor": ...}`. `?limit=` sets the page size (default 25, 1 to 100); pass `next_cursor` back as `?cursor=` for the next page, which is null on the last one (404 if the account does not exist, 422 for a bad limit or cursor) |
| `POST /api/v1/accounts/{id}/events/{event_id}/reversal` | Undo the event's whole operation (the event alone, every leg of its transfer, or every event one review resolution wrote, on whichever accounts, which puts its item back to pending; a snapshot's own reconciliation adjust is undone alone: its snapshot stays and shows `adjust_reversed` true) in one transaction, returning `{"reversals": [...]}`; undo is never held for review (404 if the event is not on that account, 409 if any event in the operation was already reversed, 422 if the event is itself a reversal) |
| `POST /api/v1/accounts/{id}/snapshots` | Record the balance a program reports: `points` (0 to 10^12), `balance_as_of` (same window as an event's `occurred_at`) and optional `external_ref`, with source `manual`. A snapshot whose `balance_as_of` is earlier than the account's latest snapshot's (equal is not) is held instead: **202** with a review item, nothing written (see [Review queue](#review-queue)). Otherwise, in one transaction it compares `points` with the ledger balance as of `balance_as_of` (the account's events with `occurred_at` at or before it, leaving out undone events and their reversals, so an undone event counts as never having happened) and, if they differ, writes one `adjust` event with source `reconciliation`, the snapshot's `snapshot_id` and `occurred_at` = `balance_as_of` for the gap. Returns `{"snapshot": ..., "ledger_points": ..., "adjust": ... or null}`; the snapshot has the same fields as in the list, `adjust_event_id` and `adjust_reversed` included. Closed accounts are allowed, as for events. Undo the adjust through its event's reversal; the snapshot stays, with `adjust_reversed` true (404 if the account does not exist, 422 for points outside 0 to 10^12, a `balance_as_of` outside the window, or a gap beyond 10^12; 409 if the snapshot already has a reconciliation adjust, which the database allows only one of) |
| `GET /api/v1/accounts/{id}/snapshots` | One page of the account's snapshots, newest `balance_as_of` first, each with `adjust_event_id` (the reconciliation adjust for it that is in force: its own, or the +gap adjust of a re-decided review item that stored it; once all are undone, the latest of them; null if it never had one) and `adjust_reversed` (true when it has had an adjust and none is in force, so the ledger and the snapshot disagree again; false with no adjust or one in force): `{"snapshots": [...], "next_cursor": ...}`, paged like the events list (404 if the account does not exist, 422 for a bad limit or cursor) |
| `POST /api/v1/transfers` | Move points between two active accounts on different programs: a `transfer_out` on `from_account_id` and a `transfer_in` on `to_account_id`, sharing a `transfer_group_id` and `occurred_at`, returning `{"transfer_group_id": ..., "events": [out, in]}`. `points_out` and `points_in` are both positive; `points_in` must equal floor(`points_out` × the pair's transfer ratio × (100 + `bonus_percent`) / 100), with optional `bonus_percent` (0 to 1000, default 0); the source balance must cover `points_out`. A transfer whose `occurred_at` is at or before the latest snapshot on either account is held as one review item: **202**, nothing written (see [Review queue](#review-queue)). Undo either leg's reversal to undo both (422 if either account does not exist or is closed, both are on the same program, the pair has no ratio, `points_in` doesn't match it, the balance is too low, an amount is not between 1 and 10^12, or `occurred_at` is outside the same window as an event's, for either account) |
| `GET /api/v1/transfer-ratios` | List the transfer ratios, ordered by id: `from_units` of `from_program_id` buy `to_units` of `to_program_id` (3:1 is 3 and 1) |
| `POST /api/v1/transfer-ratios` | Add the ratio for a program pair, one per direction (409 if the pair already has one; 422 if a program does not exist, both are the same program, or units are not between 1 and 10^6) |
| `PUT /api/v1/transfer-ratios/{id}` | Replace a ratio's `from_units` and `to_units`; past transfers keep their amounts (404 if it does not exist, 422 for units not between 1 and 10^6) |
| `GET /api/v1/balances` | Every account, closed ones included, with its program and current points summed from the ledger (portfolio value comes later, with valuations) |
| `GET /api/v1/review-items` | One page of review items, newest first: `{"review_items": [...], "next_cursor": ...}`. `?status=` is `pending` (the default), `resolved`, `dismissed` or `all`; paged like the events list. Each item has `kind` (`snapshot`, `event` or `transfer`), `status` (an item whose last resolution was fully undone is `pending` again), the held `request`, its `accounts` with program names, the snapshot(s) it was held against (`conflicts`), `allowed_actions`, a `preview` of what resolving it would write (computed when read; null once resolved), its `resolution` in force (null while pending) with the events it wrote, and `previous_resolutions`, the undone ones, oldest first, each with its action, `resolved_at`, events and `events_reversed` true (422 for a bad status, limit or cursor) |
| `GET /api/v1/review-items/{id}` | One review item, in the same shape (404 if it does not exist) |
| `POST /api/v1/review-items/{id}/resolution` | Resolve a pending item with `{"action": ...}`, writing what the action calls for in one transaction, as one undoable operation; returns 201 with the item. Snapshot items take `adjust`, `history` or `dismiss` (not `dismiss` once an earlier, undone resolution stored the snapshot); event and transfer items take `missing`, `already_counted` or `dismiss` (see [Review queue](#review-queue)). An item whose last resolution's events have all been undone can be resolved again (see [Deciding again](#deciding-again)). The held request is checked again first (404 if the item does not exist; 422 for an action that doesn't fit the item, or a request that now breaks a rule, and the item stays pending: for example a transfer the source balance no longer covers, checked for `missing`, and for `already_counted` unless a snapshot on the source account already counted it; 409 if it is resolved or dismissed and not undone, naming the events to undo first if it has any; the database allows only one decision in force per item, so two at once get a 409 too) |

### Review queue

A snapshot records what the program reported, and its reconciliation adjust brought the ledger in line with it. A write dated behind it would either count again what the program already counted or rewrite history the snapshot closed, so three endpoints hold such a request instead of writing it, answering **202 Accepted** with the review item rather than 201:

- `POST /accounts/{id}/snapshots`: `balance_as_of` earlier than the account's latest snapshot's.
- `POST /accounts/{id}/events`: `occurred_at` at or before the account's latest snapshot's `balance_as_of`.
- `POST /transfers`: `occurred_at` at or before the latest snapshot on either account (one item for the transfer).

Every other check runs first, so only a request that would otherwise have been written is held. Accounts with no snapshots never hold anything, and undo is never held. A held request writes nothing to the ledger or the snapshots until it is resolved:

| Item | Action | Writes |
| --- | --- | --- |
| snapshot | `adjust` | The snapshot, and if it differs from the ledger balance at its `balance_as_of` by a gap, an adjust of +gap dated then and −gap dated the next later snapshot's `balance_as_of`: history between the two is corrected, the current balance is unchanged |
| snapshot | `history` | The snapshot only |
| event, transfer | `missing` | The request exactly as asked; balances change |
| event, transfer | `already_counted` | The request, plus for each account a snapshot already counted it on, an adjust of minus its points dated the first such snapshot's `balance_as_of`: history before that snapshot is corrected, the current balance is unchanged on those accounts. On an account no snapshot counted it on yet (a transfer held only by the other account's snapshot), its leg changes the balance, so a source leg must be covered by the current balance |
| any | `dismiss` | Nothing; the item is marked dismissed |

Every event one resolution writes carries its `review_item_id` and `review_resolution_id`, so undoing any of them undoes all of them (and nothing an earlier resolution of the same item wrote).

#### Deciding again

If the wrong action was picked, undo it: once every event the item's resolution wrote has been undone, the item is `pending` again and can be resolved with any allowed action, without entering the request again. Resolutions are never changed or deleted: the new one supersedes the undone one, which stays on the item in `previous_resolutions`, and the database refuses a second decision in force for the same item.

- Only a resolution that wrote at least one ledger event can be undone. `dismiss`, `history`, and an `adjust` whose gap was 0 write none, so they are final.
- An older snapshot is stored by its first `adjust` or `history`, and snapshots are never deleted. Deciding it again reuses that stored snapshot instead of storing a second one: `adjust` computes its gap against it, and `history` writes nothing new. `dismiss` is no longer allowed, since it would leave the stored snapshot behind.
- The re-decided `adjust`'s +gap event doesn't carry the snapshot's `snapshot_id` (a snapshot has at most one reconciliation adjust, and the undone first one keeps it), but the snapshot list counts it as that snapshot's adjust: `adjust_event_id` points at it and `adjust_reversed` is false while it is in force. After a re-decided `history`, `adjust_reversed` stays true.

## Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 1a | Manual entry, snapshot reconciliation and its review queue, dashboard, ledger and review screens | In progress |
| 1b | Gmail ingestion with Claude extraction, Redis + RQ worker, email review queue | Planned |
| 2 | Trip planner: code-scored options, Claude ranking with a code fallback | Planned |
| 3 | Alerts for expirations, reconciliation gaps and transfer bonuses | Planned |
| Future | CSV import and any other bulk event entry | Not scheduled |
