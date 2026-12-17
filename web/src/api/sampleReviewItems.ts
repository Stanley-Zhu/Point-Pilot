import { ApiError } from "./client";
import type {
  BackdatedPreview,
  ReviewAccount,
  ReviewConflict,
  ReviewItemPage,
  ReviewItemRead,
  ReviewResolution,
  ReviewStatusFilter,
  SnapshotPreview,
} from "./reviewItems";
import { REVIEW_ACTIONS_BY_KIND } from "./reviewItems";
import { sampleBalances } from "./sampleBalances";
import { daysAgo, sampleEvents } from "./sampleEvents";

/*
 * Sample GET /api/v1/review-items responses for VITE_USE_SAMPLE=true, in the API's real shape:
 * pending items of every kind (two snapshots, one with no gap; an event; a transfer), plus a
 * resolved and a dismissed one for the status filter. Neither of those wrote events. One more
 * pending event item was resolved as missing and then undone, so it is pending again with that
 * resolution in previous_resolutions; its earn and the earn's reversal are in the sample ledger
 * and cancel out. The snapshots items were held against agree with the sample ledger at their
 * dates (so it needs no reconciliation adjusts); previews are computed from the sample events,
 * as the API computes them from the ledger.
 */

interface SampleSnapshot {
  id: number;
  account_id: number;
  points: number;
  days_ago: number;
}

// Each account's latest snapshot, as the conflicts name them.
const LATEST_SNAPSHOTS: readonly SampleSnapshot[] = [
  { id: 101, account_id: 1, points: 84200, days_ago: 12 },
  { id: 102, account_id: 2, points: 31000, days_ago: 10 },
  { id: 103, account_id: 3, points: 42650, days_ago: 20 },
  { id: 105, account_id: 5, points: 9800, days_ago: 380 },
];

function latestSnapshot(accountId: number): SampleSnapshot {
  const snapshot = LATEST_SNAPSHOTS.find((s) => s.account_id === accountId);
  if (!snapshot) throw new Error(`No sample snapshot for account ${accountId}`);
  return snapshot;
}

function conflict(accountId: number): ReviewConflict {
  const s = latestSnapshot(accountId);
  return {
    account_id: s.account_id,
    snapshot_id: s.id,
    points: s.points,
    balance_as_of: daysAgo(s.days_ago),
  };
}

function account(accountId: number): ReviewAccount {
  const a = sampleBalances().accounts.find((b) => b.account_id === accountId);
  if (!a) throw new Error(`No sample account ${accountId}`);
  return {
    account_id: a.account_id,
    program_id: a.program_id,
    program_name: a.program_name,
    currency_name: a.currency_name,
  };
}

/** The sample ledger balance at a time, by the API's rule: undone events and reversals left out. */
export function sampleBalanceAt(accountId: number, asOf: string): number {
  const events = sampleEvents(accountId);
  const undone = new Set(events.map((e) => e.reverses_event_id).filter((id) => id !== null));
  return events
    .filter((e) => e.reverses_event_id === null && !undone.has(e.id) && e.occurred_at <= asOf)
    .reduce((total, e) => total + e.points, 0);
}

function snapshotPreview(accountId: number, points: number, balanceAsOf: string): SnapshotPreview {
  const ledger = sampleBalanceAt(accountId, balanceAsOf);
  const next = latestSnapshot(accountId);
  return {
    ledger_points: ledger,
    gap: points - ledger,
    next_snapshot_id: next.id,
    next_balance_as_of: daysAgo(next.days_ago),
  };
}

/** The offsets `already_counted` would write: one per leg whose account has a later snapshot. */
function backdatedPreview(legs: readonly [number, number][], occurredAt: string): BackdatedPreview {
  return {
    offsets: legs.flatMap(([accountId, points]) => {
      const s = LATEST_SNAPSHOTS.find((x) => x.account_id === accountId);
      if (!s || daysAgo(s.days_ago) < occurredAt) return [];
      const occurred_at = daysAgo(s.days_ago);
      return [{ account_id: accountId, points: -points, occurred_at, snapshot_id: s.id }];
    }),
  };
}

const PENDING = {
  status: "pending",
  resolution: null,
  previous_resolutions: [] as ReviewResolution[],
} as const;

/** The fields of an item resolved without writing events (history or dismiss). */
function closed(
  resolutionId: number,
  action: "history" | "dismiss",
  snapshotId: number | null
): Pick<ReviewItemRead, "status" | "allowed_actions" | "resolution" | "previous_resolutions"> & {
  preview: null;
} {
  const resolution: ReviewResolution = {
    id: resolutionId,
    action,
    resolved_at: daysAgo(3),
    snapshot_id: snapshotId,
    events: [],
    events_reversed: false,
  };
  return {
    status: action === "dismiss" ? "dismissed" : "resolved",
    allowed_actions: [],
    preview: null,
    resolution,
    previous_resolutions: [],
  };
}

/** A resolution whose events have all been undone, with those events from the sample ledger. */
function undone(resolutionId: number, accountId: number, action: "missing", resolvedAt: string): ReviewResolution {
  return {
    id: resolutionId,
    action,
    resolved_at: resolvedAt,
    snapshot_id: null,
    events: sampleEvents(accountId)
      .filter((e) => e.review_resolution_id === resolutionId)
      .sort((a, b) => a.id - b.id),
    events_reversed: true,
  };
}

/** Newest first, as the API lists them. */
function sampleItems(): ReviewItemRead[] {
  const marriottStatement = daysAgo(60);
  const unitedCheck = daysAgo(30);
  const unitedBonus = daysAgo(45);
  const hyattTransfer = daysAgo(25);
  const marriottStay = daysAgo(50);
  return [
    {
      ...PENDING,
      id: 7,
      kind: "event",
      // Held, resolved as missing, then undone (the reversal in the sample ledger, at 16:00).
      created_at: daysAgo(1, 14),
      accounts: [account(2)],
      conflicts: [conflict(2)],
      allowed_actions: [...REVIEW_ACTIONS_BY_KIND.event],
      request: {
        kind: "earn",
        points: 2000,
        occurred_at: marriottStay,
        source: "manual",
        note: "Stay bonus",
      },
      preview: backdatedPreview([[2, 2000]], marriottStay),
      previous_resolutions: [undone(10, 2, "missing", daysAgo(1, 15))],
    },
    {
      ...PENDING,
      id: 6,
      kind: "snapshot",
      created_at: daysAgo(1),
      accounts: [account(2)],
      conflicts: [conflict(2)],
      allowed_actions: [...REVIEW_ACTIONS_BY_KIND.snapshot],
      request: {
        points: 25400,
        balance_as_of: marriottStatement,
        source: "manual",
        external_ref: "Statement",
      },
      preview: snapshotPreview(2, 25400, marriottStatement),
    },
    {
      ...PENDING,
      id: 5,
      kind: "event",
      created_at: daysAgo(1, 10),
      accounts: [account(3)],
      conflicts: [conflict(3)],
      allowed_actions: [...REVIEW_ACTIONS_BY_KIND.event],
      request: {
        kind: "earn",
        points: 1200,
        occurred_at: unitedBonus,
        source: "manual",
        note: "Dining bonus",
      },
      preview: backdatedPreview([[3, 1200]], unitedBonus),
    },
    {
      ...PENDING,
      id: 4,
      kind: "transfer",
      created_at: daysAgo(2),
      accounts: [account(1), account(4)],
      conflicts: [conflict(1)],
      allowed_actions: [...REVIEW_ACTIONS_BY_KIND.transfer],
      request: {
        from_account_id: 1,
        to_account_id: 4,
        points_out: 10000,
        points_in: 10000,
        occurred_at: hyattTransfer,
        source: "manual",
        note: "To World of Hyatt",
        bonus_percent: 0,
      },
      preview: backdatedPreview(
        [
          [1, -10000],
          [4, 10000],
        ],
        hyattTransfer
      ),
    },
    {
      ...PENDING,
      id: 3,
      kind: "snapshot",
      created_at: daysAgo(2, 9),
      accounts: [account(3)],
      conflicts: [conflict(3)],
      allowed_actions: [...REVIEW_ACTIONS_BY_KIND.snapshot],
      // Agrees with the ledger at its date, so `adjust` would write nothing.
      request: { points: 42650, balance_as_of: unitedCheck, source: "manual", external_ref: null },
      preview: snapshotPreview(3, 42650, unitedCheck),
    },
    {
      ...closed(9, "dismiss", null),
      id: 2,
      kind: "event",
      created_at: daysAgo(4),
      accounts: [account(5)],
      conflicts: [conflict(5)],
      request: {
        kind: "expire",
        points: -500,
        occurred_at: daysAgo(390),
        source: "manual",
        note: "Entered twice",
      },
    },
    {
      ...closed(8, "history", 106),
      id: 1,
      kind: "snapshot",
      created_at: daysAgo(5),
      accounts: [account(2)],
      conflicts: [conflict(2)],
      request: { points: 35000, balance_as_of: daysAgo(150), source: "manual", external_ref: null },
    },
  ];
}

/** GET /api/v1/review-items for sample mode. The cursor is just an offset here, as for events. */
export function sampleReviewItemsPage(
  status: ReviewStatusFilter,
  cursor: string | null,
  limit: number
): ReviewItemPage {
  const items = sampleItems().filter((i) => status === "all" || i.status === status);
  const start = cursor === null ? 0 : Number(cursor);
  const end = start + limit;
  return {
    review_items: items.slice(start, end),
    next_cursor: end < items.length ? String(end) : null,
  };
}

/** GET /api/v1/review-items/{id} for sample mode. */
export function sampleReviewItem(itemId: number): ReviewItemRead {
  const item = sampleItems().find((i) => i.id === itemId);
  if (!item) throw new ApiError(404, `/review-items/${itemId}`, [`Review item ${itemId} not found.`]);
  return item;
}
