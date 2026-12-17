import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { USE_SAMPLE, getJson, postJson } from "./client";
import { type EventReviewItem, type WriteOutcome, postMaybeHeld } from "./reviewItems";

/* Mirrors api/app/schemas/ledger_event.py (LedgerEventRead, LedgerEventPage, LedgerEventCreate,
 * ReversalsRead). Fields stay snake_case, as the API sends them, so there is no mapping layer.
 * POST .../events may hold the event for review instead of recording it (EventPostOutcome). */

// Mirrors LedgerEventKind in api/app/ledger.py (ck_ledger_events_kind).
export type LedgerEventKind =
  | "earn"
  | "burn"
  | "transfer_in"
  | "transfer_out"
  | "expire"
  | "adjust"
  | "reversal";

// Mirrors ManualEventKind in api/app/schemas/ledger_event.py: the kinds POST .../events accepts.
export type ManualEventKind = "earn" | "burn" | "expire" | "adjust";

export const MANUAL_EVENT_KINDS: readonly ManualEventKind[] = ["earn", "burn", "expire", "adjust"];

// Mirrors LedgerEventSource in api/app/ledger.py (ck_ledger_events_source).
export type LedgerEventSource = "manual" | "csv" | "email" | "reconciliation";

export interface LedgerEventRead {
  id: number;
  account_id: number;
  kind: LedgerEventKind;
  /** Signed: positive adds to the balance, negative takes away. */
  points: number;
  /** ISO 8601 with an offset. */
  occurred_at: string;
  recorded_at: string;
  source: LedgerEventSource;
  external_ref: string | null;
  note: string | null;
  transfer_group_id: string | null;
  reverses_event_id: number | null;
  snapshot_id: number | null;
  /** Set on every event a review item's resolution wrote, with that resolution's id; undoing any
   * of them undoes every event of the same resolution (never an earlier resolution's). */
  review_item_id: number | null;
  review_resolution_id: number | null;
}

export interface LedgerEventPage {
  events: LedgerEventRead[];
  /** Pass back as ?cursor= for the next page; null on the last page. */
  next_cursor: string | null;
}

export interface LedgerEventCreate {
  kind: ManualEventKind;
  points: number;
  /** ISO 8601 with an offset; the API rejects a naive time. */
  occurred_at: string;
  note: string | null;
}

export interface ReversalsRead {
  reversals: LedgerEventRead[];
}

/**
 * POST .../events: "recorded" (201) with the event, or "held" (202) with a review item when
 * occurred_at is at or before the account's latest snapshot; then nothing is in the ledger yet.
 */
export type EventPostOutcome = WriteOutcome<LedgerEventRead, EventReviewItem>;

export const EVENTS_PAGE_SIZE = 25;

export function eventsQueryKey(accountId: number) {
  return ["events", accountId] as const;
}

export async function fetchEventsPage(
  accountId: number,
  cursor: string | null
): Promise<LedgerEventPage> {
  if (USE_SAMPLE) {
    // Dynamic import keeps the sample data out of the main bundle when it isn't used.
    const { sampleEventsPage } = await import("./sampleEvents");
    return sampleEventsPage(accountId, cursor, EVENTS_PAGE_SIZE);
  }

  const params = new URLSearchParams({ limit: String(EVENTS_PAGE_SIZE) });
  if (cursor !== null) params.set("cursor", cursor);
  return getJson<LedgerEventPage>(`/accounts/${accountId}/events?${params}`);
}

/** The account's events, newest first, a page at a time. */
export function useAccountEvents(accountId: number, enabled = true) {
  return useInfiniteQuery({
    queryKey: eventsQueryKey(accountId),
    queryFn: ({ pageParam }) => fetchEventsPage(accountId, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled,
  });
}

/*
 * Writes need the API: sample mode has no store to write to, and faking one would let the
 * sample ledger and sample balances disagree. The page hides its write controls in sample mode;
 * these throw as a backstop.
 */
function refuseInSampleMode() {
  if (USE_SAMPLE) throw new Error("Sample data is read-only.");
}

export async function createEvent(
  accountId: number,
  body: LedgerEventCreate
): Promise<EventPostOutcome> {
  refuseInSampleMode();
  return postMaybeHeld<LedgerEventRead, EventReviewItem>(`/accounts/${accountId}/events`, body);
}

export async function reverseEvent(accountId: number, eventId: number): Promise<ReversalsRead> {
  refuseInSampleMode();
  return postJson<ReversalsRead>(`/accounts/${accountId}/events/${eventId}/reversal`);
}

/*
 * Every events query is invalidated, not just this account's: undoing a transfer also reverses
 * its leg on the other account. Balances change with any write; a new event may have been held
 * for review instead, and undoing a review decision puts its item back in the pending queue (the
 * nav's count and the Review page).
 */
function useInvalidateLedger() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["events"] }),
      queryClient.invalidateQueries({ queryKey: ["balances"] }),
      queryClient.invalidateQueries({ queryKey: ["review-items"] }),
    ]);
}

export function useCreateEvent(accountId: number) {
  const invalidate = useInvalidateLedger();
  return useMutation({
    mutationFn: (body: LedgerEventCreate) => createEvent(accountId, body),
    onSuccess: invalidate,
  });
}

export function useReverseEvent(accountId: number) {
  const invalidate = useInvalidateLedger();
  return useMutation({
    mutationFn: (eventId: number) => reverseEvent(accountId, eventId),
    // Settled, not just success: a 409 means the list on screen is out of date too.
    onSettled: invalidate,
  });
}
