import { USE_SAMPLE } from "./client";
import type { LedgerEventRead } from "./ledgerEvents";
import { type TransferReviewItem, type WriteOutcome, postMaybeHeld } from "./reviewItems";

/* Mirrors api/app/schemas/transfer.py (TransferCreate, TransferRead). Fields stay snake_case, as
 * the API sends them, so there is no mapping layer. No screen uses it yet. */

export interface TransferCreate {
  from_account_id: number;
  to_account_id: number;
  /** Positive; the out leg is stored negative. */
  points_out: number;
  /** Must be floor(points_out × the pair's ratio × (100 + bonus_percent) / 100). */
  points_in: number;
  /** ISO 8601 with an offset; the API rejects a naive time. */
  occurred_at: string;
  note?: string | null;
  /** Such as 30 for +30%; 0 to 1000, default 0. */
  bonus_percent?: number;
}

export interface TransferRead {
  transfer_group_id: string;
  /** The out leg, then the in leg. */
  events: LedgerEventRead[];
}

/**
 * POST /transfers: "recorded" (201) with both legs, or "held" (202) with one review item when
 * occurred_at is at or before the latest snapshot on either account; then nothing is written yet.
 */
export type TransferPostOutcome = WriteOutcome<TransferRead, TransferReviewItem>;

/** Record a transfer, or have it held for review. Writes need the API, as for events. */
export async function createTransfer(body: TransferCreate): Promise<TransferPostOutcome> {
  if (USE_SAMPLE) throw new Error("Sample data is read-only.");
  return postMaybeHeld<TransferRead, TransferReviewItem>("/transfers", body);
}
