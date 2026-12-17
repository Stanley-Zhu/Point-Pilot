import type { LedgerEventRead } from "../api/ledgerEvents";
import type {
  ReviewAction,
  ReviewConflict,
  ReviewItemKind,
  ReviewItemRead,
  ReviewStatus,
} from "../api/reviewItems";
import { formatPoints } from "./balanceDisplay";
import { EVENT_KIND_LABEL, formatOccurredAt, formatSignedPoints } from "./ledgerDisplay";

/*
 * Plain-language text for review items, built from the item's own fields only, so a card
 * explains itself without another request.
 */

export const REVIEW_ACTION_LABEL: Record<ReviewAction, string> = {
  adjust: "Include and correct history",
  history: "Log as history",
  missing: "Missing from balance — add it",
  already_counted: "Already counted",
  dismiss: "Discard",
};

/** What happened, for a decided item and for the confirmation after resolving one. */
export const REVIEW_ACTION_RESULT: Record<ReviewAction, string> = {
  adjust: "Included, and balance history corrected",
  history: "Logged as history",
  missing: "Added as missing from the balance",
  already_counted: "Recorded as already counted",
  dismiss: "Discarded",
};

export const REVIEW_KIND_LABEL: Record<ReviewItemKind, string> = {
  snapshot: "Older balance",
  event: "Backdated event",
  transfer: "Backdated transfer",
};

export const REVIEW_STATUS_LABEL: Record<ReviewStatus, string> = {
  pending: "Pending",
  resolved: "Resolved",
  dismissed: "Dismissed",
};

function accountOf(item: ReviewItemRead, accountId: number) {
  return item.accounts.find((a) => a.account_id === accountId);
}

/** The account's program name; the id if the item somehow doesn't carry it. */
export function reviewAccountName(item: ReviewItemRead, accountId: number): string {
  return accountOf(item, accountId)?.program_name ?? `Account ${accountId}`;
}

function currencyOf(item: ReviewItemRead, accountId: number): string {
  return accountOf(item, accountId)?.currency_name ?? "points";
}

/** The account a snapshot or event item is on: its only account. */
function soleAccountId(item: ReviewItemRead): number {
  return item.accounts[0]?.account_id ?? item.conflicts[0]?.account_id ?? 0;
}

function amount(item: ReviewItemRead, accountId: number, points: number): string {
  return `${formatPoints(points)} ${currencyOf(item, accountId)}`;
}

function signedAmount(item: ReviewItemRead, accountId: number, points: number): string {
  return `${formatSignedPoints(points)} ${currencyOf(item, accountId)}`;
}

/** Each account a request touches, with the signed points it would add there. */
function legs(item: ReviewItemRead): [number, number][] {
  if (item.kind === "transfer") {
    const r = item.request;
    return [
      [r.from_account_id, -r.points_out],
      [r.to_account_id, r.points_in],
    ];
  }
  if (item.kind === "event") return [[soleAccountId(item), item.request.points]];
  return [];
}

/** The card's heading, such as "Backdated earn on United MileagePlus". */
export function reviewItemTitle(item: ReviewItemRead): string {
  switch (item.kind) {
    case "snapshot":
      return `Older balance for ${reviewAccountName(item, soleAccountId(item))}`;
    case "event":
      return `Backdated ${EVENT_KIND_LABEL[item.request.kind].toLowerCase()} on ${reviewAccountName(item, soleAccountId(item))}`;
    case "transfer":
      return `Backdated transfer from ${reviewAccountName(item, item.request.from_account_id)} to ${reviewAccountName(item, item.request.to_account_id)}`;
  }
}

function withNote(note: string | null): string {
  return note ? `, noted “${note}”` : "";
}

/** The held request, in words. */
export function heldDescription(item: ReviewItemRead): string {
  switch (item.kind) {
    case "snapshot": {
      const r = item.request;
      const id = soleAccountId(item);
      const ref = r.external_ref ? ` (reference “${r.external_ref}”)` : "";
      return `${reviewAccountName(item, id)} reported ${amount(item, id, r.points)} as of ${formatOccurredAt(r.balance_as_of)}${ref}.`;
    }
    case "event": {
      const r = item.request;
      const id = soleAccountId(item);
      return `${EVENT_KIND_LABEL[r.kind]} of ${signedAmount(item, id, r.points)} on ${formatOccurredAt(r.occurred_at)}${withNote(r.note)}.`;
    }
    case "transfer": {
      const r = item.request;
      const bonus = r.bonus_percent > 0 ? `, with a ${r.bonus_percent}% bonus` : "";
      return (
        `${amount(item, r.from_account_id, r.points_out)} from ${reviewAccountName(item, r.from_account_id)} ` +
        `became ${amount(item, r.to_account_id, r.points_in)} at ${reviewAccountName(item, r.to_account_id)} ` +
        `on ${formatOccurredAt(r.occurred_at)}${bonus}${withNote(r.note)}.`
      );
    }
  }
}

function conflictText(item: ReviewItemRead, c: ReviewConflict): string {
  return `${amount(item, c.account_id, c.points)} as of ${formatOccurredAt(c.balance_as_of)}`;
}

/** Why it was held: the snapshot(s) it conflicts with, with their points and dates. */
export function heldReason(item: ReviewItemRead): string {
  if (item.kind === "snapshot") {
    const c = item.conflicts[0];
    if (!c) return "It's older than the account's latest snapshot.";
    return `It's older than ${reviewAccountName(item, c.account_id)}'s latest snapshot, ${conflictText(item, c)}.`;
  }
  const which = item.conflicts
    .map((c) => `on ${reviewAccountName(item, c.account_id)} (${conflictText(item, c)})`)
    .join(" and ");
  return `It's dated on or before the latest snapshot ${which}, which may already count it.`;
}

/** What the preview says about the choices, or null once the item is decided. */
export function previewDescription(item: ReviewItemRead): string | null {
  if (item.preview === null) return null;
  if (item.kind === "snapshot") {
    const p = item.preview;
    const id = soleAccountId(item);
    if (p.gap === 0) {
      return `The ledger shows the same ${amount(item, id, p.ledger_points)} on that date, so including it corrects nothing.`;
    }
    return (
      `The ledger shows ${amount(item, id, p.ledger_points)} on that date, ` +
      `a gap of ${signedAmount(item, id, p.gap)}.`
    );
  }
  const offsets = item.preview.offsets;
  if (offsets.length === 0) return "“Already counted” would write no offset.";
  const parts = offsets.map(
    (o) =>
      `an adjust of ${signedAmount(item, o.account_id, o.points)} on ${reviewAccountName(item, o.account_id)}, dated ${formatOccurredAt(o.occurred_at)}`
  );
  return `“Already counted” would also write ${parts.join(" and ")}, at the snapshot that counted it.`;
}

function balanceChanges(item: ReviewItemRead, changes: [number, number][]): string {
  return changes
    .map(([id, points]) => `${reviewAccountName(item, id)} changes by ${signedAmount(item, id, points)}`)
    .join(" and ");
}

/**
 * Whether an earlier, undone decision already stored this snapshot item's snapshot. Deciding it
 * again reuses that snapshot (snapshots are never deleted), so only adjust or history is left.
 */
export function isSnapshotStored(item: ReviewItemRead): boolean {
  return item.kind === "snapshot" && item.previous_resolutions.some((r) => r.snapshot_id !== null);
}

/** The one-line consequence shown under an action's button. */
export function actionConsequence(item: ReviewItemRead, action: ReviewAction): string {
  const stored = isSnapshotStored(item);
  switch (action) {
    case "adjust": {
      if (item.kind === "snapshot" && item.preview) {
        const p = item.preview;
        if (p.gap === 0) {
          return stored
            ? "The ledger already agrees with the saved snapshot, so nothing is written."
            : "The snapshot is saved; the ledger already agrees, so no balance changes.";
        }
        if (p.next_balance_as_of) {
          return (
            `Balance history from ${formatOccurredAt(item.request.balance_as_of)} to ` +
            `${formatOccurredAt(p.next_balance_as_of)} is corrected by ` +
            `${signedAmount(item, soleAccountId(item), p.gap)}; the current balance is unchanged.`
          );
        }
      }
      return "Balance history between this snapshot and the next is corrected; the current balance is unchanged.";
    }
    case "history":
      return stored
        ? "The saved snapshot stays as a record only; no balance changes."
        : "Saved as a record only; no balance changes.";
    case "missing":
      return item.kind === "event"
        ? `The balance changes by ${signedAmount(item, soleAccountId(item), item.request.points)}.`
        : `${balanceChanges(item, legs(item))}.`;
    case "already_counted": {
      // An account with no snapshot after the request gets no offset, so its balance does change.
      const offset = new Set(item.preview && "offsets" in item.preview ? item.preview.offsets.map((o) => o.account_id) : []);
      const uncovered = legs(item).filter(([id]) => !offset.has(id));
      if (uncovered.length === 0) {
        return item.kind === "transfer"
          ? "Recorded in history with offsets; the current balances are unchanged."
          : "Recorded in history with an offset; the current balance is unchanged.";
      }
      if (offset.size === 0) return `Recorded in history with no offset: ${balanceChanges(item, uncovered)}.`;
      return `Recorded in history with an offset; ${balanceChanges(item, uncovered)}.`;
    }
    case "dismiss":
      return "Nothing is saved, and this can't be undone.";
  }
}

/** A ledger event a resolution wrote, such as "Adjust of +1,400 points on Marriott Bonvoy, dated …". */
export function describeWrittenEvent(item: ReviewItemRead, e: LedgerEventRead): string {
  return `${EVENT_KIND_LABEL[e.kind]} of ${signedAmount(item, e.account_id, e.points)} on ${reviewAccountName(item, e.account_id)}, dated ${formatOccurredAt(e.occurred_at)}`;
}

/** "1 ledger event", "2 ledger events". */
export function ledgerEventCount(n: number): string {
  return n === 1 ? "1 ledger event" : `${formatPoints(n)} ledger events`;
}

/** The notice the ledger shows when a new event was held instead of added. */
export function heldEventNotice(item: ReviewItemRead): string {
  const c = item.conflicts[0];
  const snapshot = c ? ` (${conflictText(item, c)})` : "";
  return `Held for review: dated on or before the latest snapshot${snapshot}. It isn't in the ledger yet.`;
}
