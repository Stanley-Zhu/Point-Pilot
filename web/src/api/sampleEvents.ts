import { ApiError } from "./client";
import type { LedgerEventKind, LedgerEventPage, LedgerEventRead } from "./ledgerEvents";

/** An ISO timestamp `days` before now at a fixed local time, so the sample stays recent. */
export function daysAgo(days: number, hour = 12): string {
  const d = new Date();
  d.setDate(d.getDate() - days);
  d.setHours(hour, 0, 0, 0);
  return d.toISOString();
}

interface SampleEvent {
  account_id: number;
  kind: LedgerEventKind;
  points: number;
  days_ago: number;
  note?: string;
  transfer_group_id?: string;
  /** Hour of the day (local), when the order within a day matters; noon otherwise. */
  hour?: number;
  /** Index into SAMPLE_EVENTS of the event this one reverses. */
  reverses?: number;
  /** The review item and resolution that wrote it (see sampleReviewItems). */
  review?: { item: number; resolution: number };
}

const TRANSFER_GROUP = "6f1c2a4e-8b3d-4c5a-9e7f-1a2b3c4d5e6f";

/*
 * Each account's events sum to its points in sampleBalances (the sample data test checks it).
 * Chase has more than a page of them, so "Load more" shows, plus an undone earn and one leg of a
 * transfer to Hyatt. Marriott has an earn a review item's resolution wrote, since undone, which
 * put that item back to pending (sampleReviewItems' item 7).
 */
const SAMPLE_EVENTS: readonly SampleEvent[] = [
  // Chase Ultimate Rewards: 28 × 3,000 − 20,000 + 20,200 = 84,200.
  ...Array.from({ length: 28 }, (_, i): SampleEvent => ({
    account_id: 1,
    kind: "earn",
    points: 3000,
    days_ago: 30 * (28 - i),
    note: "Card spend",
  })),
  { account_id: 1, kind: "transfer_out", points: -20000, days_ago: 40, note: "To World of Hyatt", transfer_group_id: TRANSFER_GROUP },
  { account_id: 1, kind: "earn", points: 20200, days_ago: 15, note: "Referral bonus" },
  { account_id: 1, kind: "earn", points: 5000, days_ago: 10, note: "Entered twice by mistake" },
  { account_id: 1, kind: "reversal", points: -5000, days_ago: 5, reverses: 30 },
  // Marriott Bonvoy: 31,000.
  { account_id: 2, kind: "earn", points: 35000, days_ago: 200, note: "Welcome bonus" },
  { account_id: 2, kind: "burn", points: -10000, days_ago: 90, note: "Free night" },
  { account_id: 2, kind: "earn", points: 6000, days_ago: 30, note: "Stay" },
  // United MileagePlus: 42,650.
  { account_id: 3, kind: "earn", points: 50000, days_ago: 300, note: "Sign-up bonus" },
  { account_id: 3, kind: "burn", points: -12500, days_ago: 120, note: "Award flight" },
  { account_id: 3, kind: "adjust", points: 5150, days_ago: 60, note: "Posted after the statement" },
  // World of Hyatt: −1,500, the negative balance the dashboard flags.
  { account_id: 4, kind: "transfer_in", points: 20000, days_ago: 40, note: "From Chase Ultimate Rewards", transfer_group_id: TRANSFER_GROUP },
  { account_id: 4, kind: "burn", points: -21500, days_ago: 20, note: "Park Hyatt night" },
  // Delta SkyMiles (closed): 9,800.
  { account_id: 5, kind: "earn", points: 12000, days_ago: 700, note: "Flights" },
  { account_id: 5, kind: "expire", points: -2200, days_ago: 400 },
  // Last, so the indexes above stay put. Review item 7 resolved as missing, then undone.
  { account_id: 2, kind: "earn", points: 2000, days_ago: 50, note: "Stay bonus", review: { item: 7, resolution: 10 } },
  { account_id: 2, kind: "reversal", points: -2000, days_ago: 1, hour: 16, reverses: 42 },
];

function toRead(e: SampleEvent, index: number): LedgerEventRead {
  const occurred_at = daysAgo(e.days_ago, e.hour);
  return {
    id: index + 1,
    account_id: e.account_id,
    kind: e.kind,
    points: e.points,
    occurred_at,
    recorded_at: occurred_at,
    source: "manual",
    external_ref: null,
    note: e.note ?? null,
    transfer_group_id: e.transfer_group_id ?? null,
    reverses_event_id: e.reverses === undefined ? null : e.reverses + 1,
    snapshot_id: null,
    review_item_id: e.review?.item ?? null,
    review_resolution_id: e.review?.resolution ?? null,
  };
}

/** Every sample event for an account, newest first, as the API orders them. */
export function sampleEvents(accountId: number): LedgerEventRead[] {
  return SAMPLE_EVENTS.map(toRead)
    .filter((e) => e.account_id === accountId)
    .sort((a, b) => b.occurred_at.localeCompare(a.occurred_at) || b.id - a.id);
}

/**
 * Sample GET /api/v1/accounts/{id}/events response for VITE_USE_SAMPLE=true, in the API's real
 * shape. The cursor is just an offset here; clients treat it as opaque either way.
 */
export function sampleEventsPage(
  accountId: number,
  cursor: string | null,
  limit: number
): LedgerEventPage {
  const events = sampleEvents(accountId);
  if (events.length === 0) {
    throw new ApiError(404, `/accounts/${accountId}/events`, [`Account ${accountId} not found.`]);
  }
  const start = cursor === null ? 0 : Number(cursor);
  const end = start + limit;
  return {
    events: events.slice(start, end),
    next_cursor: end < events.length ? String(end) : null,
  };
}
