import { USE_SAMPLE, getJson } from "./client";
import type { LedgerEventRead } from "./ledgerEvents";
import { type SnapshotReviewItem, type WriteOutcome, postMaybeHeld } from "./reviewItems";

/* Mirrors api/app/schemas/balance_snapshot.py (BalanceSnapshotRead, BalanceSnapshotPage,
 * BalanceSnapshotCreate, RecordedSnapshotRead). Fields stay snake_case, as the API sends them,
 * so there is no mapping layer. */

// Mirrors SnapshotSource in api/app/ledger.py (ck_balance_snapshots_source).
export type SnapshotSource = "manual" | "email";

export interface BalanceSnapshotRead {
  id: number;
  account_id: number;
  /** The balance the program reported; never negative. */
  points: number;
  /** ISO 8601 with an offset: when the program says the balance was true. */
  balance_as_of: string;
  source: SnapshotSource;
  external_ref: string | null;
  /** The reconciliation adjust for this snapshot that is in force: its own, or the +gap adjust of
   * a re-decided review item that stored it. Once all are undone, the latest of them (the
   * reversal is in the account's events). Null if the ledger already agreed. */
  adjust_event_id: number | null;
  /** True when the snapshot has had an adjust and none is in force (its own, or a re-decided
   * review item's), so the ledger and the snapshot disagree again; the snapshot itself stays.
   * False when there is no adjust or one is in force. */
  adjust_reversed: boolean;
}

export interface BalanceSnapshotPage {
  snapshots: BalanceSnapshotRead[];
  /** Pass back as ?cursor= for the next page; null on the last page. */
  next_cursor: string | null;
}

export interface BalanceSnapshotCreate {
  points: number;
  /** ISO 8601 with an offset; the API rejects a naive time. */
  balance_as_of: string;
  external_ref?: string | null;
}

export interface RecordedSnapshotRead {
  snapshot: BalanceSnapshotRead;
  /** The ledger balance as of balance_as_of, before the adjust. */
  ledger_points: number;
  /** The reconciliation adjust that closed the gap; null when the ledger already agreed. */
  adjust: LedgerEventRead | null;
}

/**
 * POST .../snapshots: "recorded" (201) with the snapshot and its adjust, or "held" (202) with a
 * review item when balance_as_of is earlier than the account's latest snapshot's (equal is
 * recorded); then nothing is stored yet.
 */
export type SnapshotPostOutcome = WriteOutcome<RecordedSnapshotRead, SnapshotReviewItem>;

export const SNAPSHOTS_PAGE_SIZE = 25;

export function snapshotsQueryKey(accountId: number) {
  return ["snapshots", accountId] as const;
}

export async function fetchSnapshotsPage(
  accountId: number,
  cursor: string | null
): Promise<BalanceSnapshotPage> {
  if (USE_SAMPLE) {
    // No sample snapshots: the sample ledger has no reconciliation adjusts for them to explain.
    return { snapshots: [], next_cursor: null };
  }

  const params = new URLSearchParams({ limit: String(SNAPSHOTS_PAGE_SIZE) });
  if (cursor !== null) params.set("cursor", cursor);
  return getJson<BalanceSnapshotPage>(`/accounts/${accountId}/snapshots?${params}`);
}

/** Record a balance; the API reconciles the ledger with it, or holds an older snapshot for
 * review. Writes need the API, as for events. */
export async function createSnapshot(
  accountId: number,
  body: BalanceSnapshotCreate
): Promise<SnapshotPostOutcome> {
  if (USE_SAMPLE) throw new Error("Sample data is read-only.");
  const path = `/accounts/${accountId}/snapshots`;
  return postMaybeHeld<RecordedSnapshotRead, SnapshotReviewItem>(path, body);
}
