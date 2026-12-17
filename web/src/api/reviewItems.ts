import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, USE_SAMPLE, getJson, postJson, postJsonWithStatus } from "./client";
import type { LedgerEventKind, LedgerEventRead, LedgerEventSource } from "./ledgerEvents";
import type { SnapshotSource } from "./snapshots";

/* Mirrors api/app/schemas/review_item.py (ReviewItemRead and its parts, ReviewItemPage,
 * ReviewResolutionCreate) and the held request shapes in api/app/review_queue.py. Fields stay
 * snake_case, as the API sends them, so there is no mapping layer.
 *
 * A review item is a request the API held instead of writing, because it is dated behind an
 * account's latest balance snapshot: an older snapshot, or an event or transfer at or before the
 * latest snapshot. POST /accounts/{id}/snapshots, POST /accounts/{id}/events and POST /transfers
 * answer 202 with the item instead of 201 (see WriteOutcome). Nothing is written until the item
 * is resolved with one of its allowed_actions.
 *
 * Undoing every event a resolution wrote puts its item back to pending, to be decided again
 * without retyping the request; the undone resolution moves to previous_resolutions. A
 * resolution that wrote no events (dismiss, history, an adjust with no gap) is final. */

// Mirrors ReviewItemKind in api/app/review_queue.py (ck_review_items_kind).
export type ReviewItemKind = "snapshot" | "event" | "transfer";

// Mirrors ReviewAction in api/app/review_queue.py (ck_review_resolutions_action).
export type ReviewAction = "adjust" | "history" | "missing" | "already_counted" | "dismiss";

// Mirrors ReviewStatus in api/app/review_queue.py; derived from the current resolution (none, or
// all its events undone, is pending), not stored.
export type ReviewStatus = "pending" | "resolved" | "dismissed";

// Mirrors ReviewStatusFilter in api/app/schemas/review_item.py: GET /review-items?status=.
export type ReviewStatusFilter = ReviewStatus | "all";

/**
 * Mirrors ACTIONS_BY_KIND in api/app/review_queue.py. A pending item's allowed_actions says the
 * same, except that a snapshot item whose snapshot an earlier, undone resolution stored no longer
 * offers `dismiss`; this is for labels and help text that don't have an item at hand.
 * - snapshot `adjust`: store it and correct history between it and the next snapshot (+gap at
 *   its date, −gap at the next snapshot's); the current balance doesn't change.
 * - snapshot `history`: store it as a record only; nothing in the ledger changes.
 * - event/transfer `missing`: the program never counted it; record it as asked, balances change.
 * - event/transfer `already_counted`: the program already counted it; record it and offset it at
 *   the first snapshot after it on each account that counted it; current balances don't change.
 * - `dismiss`: drop it; nothing is written.
 */
export const REVIEW_ACTIONS_BY_KIND: Readonly<Record<ReviewItemKind, readonly ReviewAction[]>> = {
  snapshot: ["adjust", "history", "dismiss"],
  event: ["missing", "already_counted", "dismiss"],
  transfer: ["missing", "already_counted", "dismiss"],
};

/** Mirrors HeldSnapshot: the snapshot as it was posted, with its source. */
export interface HeldSnapshotRequest {
  points: number;
  /** ISO 8601 with an offset. */
  balance_as_of: string;
  source: SnapshotSource;
  external_ref: string | null;
}

/** Mirrors HeldEvent: the manual event as it was posted, with its source. */
export interface HeldEventRequest {
  kind: LedgerEventKind;
  /** Signed, as it would be stored. */
  points: number;
  occurred_at: string;
  source: LedgerEventSource;
  note: string | null;
}

/** Mirrors HeldTransfer: the transfer as it was posted, with its source. */
export interface HeldTransferRequest {
  from_account_id: number;
  to_account_id: number;
  /** Positive; the out leg would be stored negative. */
  points_out: number;
  points_in: number;
  occurred_at: string;
  source: LedgerEventSource;
  note: string | null;
  bonus_percent: number;
}

/** An account the request is on, with its program's name, so the screen needs no other call. */
export interface ReviewAccount {
  account_id: number;
  program_id: number;
  program_name: string;
  currency_name: string;
}

/** The snapshot the request was held against: the account's latest one when it was held. */
export interface ReviewConflict {
  account_id: number;
  snapshot_id: number;
  points: number;
  balance_as_of: string;
}

export interface ReviewResolution {
  id: number;
  action: ReviewAction;
  resolved_at: string;
  /** For adjust and history, the item's stored snapshot: the one this resolution stored, or the
   * one an earlier resolution stored and this re-decision reused. Null for the other actions. */
  snapshot_id: number | null;
  /** Every event the resolution wrote, oldest first; one operation, so undoing any undoes all.
   * Empty for dismiss, history, or an adjust with no gap. */
  events: LedgerEventRead[];
  /** True once every one of those events has been undone, which puts the item back to pending;
   * always true in previous_resolutions, never with no events. */
  events_reversed: boolean;
}

/** What `adjust` would write for a pending snapshot item, computed when the item was read. */
export interface SnapshotPreview {
  /** The ledger balance as of the held snapshot's balance_as_of, now. */
  ledger_points: number;
  /** Held points minus ledger_points: `adjust` writes +gap at balance_as_of and −gap at
   * next_balance_as_of, or nothing when 0. */
  gap: number;
  next_snapshot_id: number | null;
  next_balance_as_of: string | null;
}

/** One adjust `already_counted` would add besides the request itself. */
export interface ReviewOffset {
  account_id: number;
  /** Minus the leg's points on that account. */
  points: number;
  /** The balance_as_of of the first snapshot at or after the request: the one that counted it. */
  occurred_at: string;
  snapshot_id: number;
}

/** What `already_counted` would add for a pending event or transfer item, computed when read.
 * `missing` adds the request alone. */
export interface BackdatedPreview {
  offsets: ReviewOffset[];
}

interface ReviewItemBase {
  id: number;
  status: ReviewStatus;
  created_at: string;
  /** The request's account, or a transfer's from then to account. */
  accounts: ReviewAccount[];
  /** One snapshot, or one per transfer leg that conflicted. */
  conflicts: ReviewConflict[];
  /** What POST .../resolution accepts now; empty once resolved or dismissed. */
  allowed_actions: ReviewAction[];
  /** The resolution in force; null while pending, including once the last one was undone. */
  resolution: ReviewResolution | null;
  /** Undone resolutions, oldest first; each put the item back to pending. Empty if none. */
  previous_resolutions: ReviewResolution[];
}

export interface SnapshotReviewItem extends ReviewItemBase {
  kind: "snapshot";
  request: HeldSnapshotRequest;
  /** Null once resolved or dismissed. */
  preview: SnapshotPreview | null;
}

export interface EventReviewItem extends ReviewItemBase {
  kind: "event";
  request: HeldEventRequest;
  preview: BackdatedPreview | null;
}

export interface TransferReviewItem extends ReviewItemBase {
  kind: "transfer";
  request: HeldTransferRequest;
  preview: BackdatedPreview | null;
}

/** Narrow on `kind` to reach the request and preview shapes. */
export type ReviewItemRead = SnapshotReviewItem | EventReviewItem | TransferReviewItem;

export interface ReviewItemPage {
  review_items: ReviewItemRead[];
  /** Pass back as ?cursor= for the next page; null on the last page. */
  next_cursor: string | null;
}

export interface ReviewResolutionCreate {
  action: ReviewAction;
}

/**
 * What a POST that may be held resolves to: "recorded" (201) with what was written, or "held"
 * (202) with the review item, in which case nothing was written yet.
 */
export type WriteOutcome<Recorded, Item extends ReviewItemRead> =
  | { outcome: "recorded"; recorded: Recorded }
  | { outcome: "held"; review_item: Item };

/** POST to an endpoint that may hold its request for review, telling the two outcomes apart. */
export async function postMaybeHeld<Recorded, Item extends ReviewItemRead>(
  path: string,
  body: unknown
): Promise<WriteOutcome<Recorded, Item>> {
  const { status, body: result } = await postJsonWithStatus<Recorded | Item>(path, body);
  return status === 202
    ? { outcome: "held", review_item: result as Item }
    : { outcome: "recorded", recorded: result as Recorded };
}

export const REVIEW_ITEMS_PAGE_SIZE = 25;

export function reviewItemsQueryKey(status: ReviewStatusFilter) {
  return ["review-items", "list", status] as const;
}

export function reviewItemQueryKey(itemId: number) {
  return ["review-items", "item", itemId] as const;
}

export async function fetchReviewItemsPage(
  status: ReviewStatusFilter,
  cursor: string | null
): Promise<ReviewItemPage> {
  if (USE_SAMPLE) {
    // Dynamic import keeps the sample data out of the main bundle when it isn't used.
    const { sampleReviewItemsPage } = await import("./sampleReviewItems");
    return sampleReviewItemsPage(status, cursor, REVIEW_ITEMS_PAGE_SIZE);
  }

  const params = new URLSearchParams({ status, limit: String(REVIEW_ITEMS_PAGE_SIZE) });
  if (cursor !== null) params.set("cursor", cursor);
  return getJson<ReviewItemPage>(`/review-items?${params}`);
}

export async function fetchReviewItem(itemId: number): Promise<ReviewItemRead> {
  if (USE_SAMPLE) {
    const { sampleReviewItem } = await import("./sampleReviewItems");
    return sampleReviewItem(itemId);
  }

  return getJson<ReviewItemRead>(`/review-items/${itemId}`);
}

/** Review items with a status (pending by default), newest first, a page at a time. */
export function useReviewItems(status: ReviewStatusFilter = "pending") {
  return useInfiniteQuery({
    queryKey: reviewItemsQueryKey(status),
    queryFn: ({ pageParam }) => fetchReviewItemsPage(status, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
}

export function useReviewItem(itemId: number, enabled = true) {
  return useQuery({
    queryKey: reviewItemQueryKey(itemId),
    queryFn: () => fetchReviewItem(itemId),
    enabled,
  });
}

/**
 * Resolve a pending item (never resolved, or its last resolution fully undone); returns the item,
 * now resolved or dismissed, with the events written. The API answers 409 if it is resolved and
 * not undone (naming the events to undo first), and 422 if the action doesn't fit the item or
 * the request now breaks a rule (the item stays pending). Writes need the API, as for events.
 */
export async function resolveReviewItem(itemId: number, action: ReviewAction): Promise<ReviewItemRead> {
  if (USE_SAMPLE) throw new Error("Sample data is read-only.");
  const body: ReviewResolutionCreate = { action };
  return postJson<ReviewItemRead>(`/review-items/${itemId}/resolution`, body);
}

/** How many items are pending, from the first page of the pending list (the nav's count).
 * `more` is true when there are further pages, since the API sends no total. Null until loaded
 * or after a failed load. Shares its query with the Review page's Pending list. */
export function usePendingReviewCount(): { count: number; more: boolean } | null {
  const pending = useReviewItems("pending");
  const first = pending.data?.pages[0];
  if (!first) return null;
  return { count: first.review_items.length, more: first.next_cursor !== null };
}

/*
 * A resolution can write events, snapshots and transfers on any account, so every review list,
 * ledger, snapshot list and balance is refreshed.
 */
export function useInvalidateAfterReview() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["review-items"] }),
      queryClient.invalidateQueries({ queryKey: ["events"] }),
      queryClient.invalidateQueries({ queryKey: ["snapshots"] }),
      queryClient.invalidateQueries({ queryKey: ["balances"] }),
    ]);
}

/*
 * Refreshes after success, and after a 422: the item stays pending, but the refusal usually
 * follows a change elsewhere (a transfer the balance no longer covers), so its preview and the
 * balances are refetched while its card, and the message on it, stay. A 409 is not refreshed
 * here: refetching would drop the item from the Pending list and the message with it, so the
 * card offers a Refresh button instead (useInvalidateAfterReview).
 */
export function useResolveReviewItem() {
  const invalidate = useInvalidateAfterReview();
  return useMutation({
    mutationFn: ({ itemId, action }: { itemId: number; action: ReviewAction }) =>
      resolveReviewItem(itemId, action),
    onSuccess: invalidate,
    onError: (error) => (error instanceof ApiError && error.status === 422 ? invalidate() : undefined),
  });
}
