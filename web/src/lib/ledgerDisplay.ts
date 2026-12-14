import type { LedgerEventKind, LedgerEventRead, ManualEventKind } from "../api/ledgerEvents";
import { formatPoints } from "./balanceDisplay";

export const EVENT_KIND_LABEL: Record<LedgerEventKind, string> = {
  earn: "Earn",
  burn: "Burn",
  transfer_in: "Transfer in",
  transfer_out: "Transfer out",
  expire: "Expire",
  adjust: "Adjust",
  reversal: "Reversal",
};

/** What each manual kind means, shown under the points field so the sign is never a guess. */
export const MANUAL_KIND_HINT: Record<ManualEventKind, string> = {
  earn: "Points added. Enter the amount; it's recorded as positive.",
  burn: "Points spent. Enter the amount; it's recorded as negative.",
  expire: "Points lost to expiry. Enter the amount; it's recorded as negative.",
  adjust: "A correction. Enter a positive number to add points or a negative one to remove them.",
};

/**
 * The signed points to send for what the user typed. Earn, burn and expire take an unsigned
 * amount and the kind supplies the sign, so a burn can't be recorded as a gain by a missing
 * minus. Adjust can go either way, so it keeps the user's sign. Null if the input isn't valid.
 */
export function signedPoints(kind: ManualEventKind, input: string): number | null {
  // Thousands separators and spaces are what people type when copying a statement.
  const text = input.replace(/[,\s]/g, "");
  if (!/^[+-]?\d+$/.test(text)) return null;
  const n = Number(text);
  if (!Number.isSafeInteger(n)) return null;
  if (kind === "adjust") return n === 0 ? null : n;
  if (n <= 0) return null;
  return kind === "earn" ? n : -n;
}

/** Why `signedPoints` rejected the input, phrased for the field it came from. */
export function pointsError(kind: ManualEventKind): string {
  return kind === "adjust"
    ? "Enter a whole number other than 0, with a minus sign to remove points."
    : "Enter a whole number greater than 0, without a sign.";
}

/** Points with an explicit sign, so a gain and a loss read differently at a glance. */
export function formatSignedPoints(n: number): string {
  // A true minus sign, which screen readers read as "minus" rather than "dash".
  return n > 0 ? `+${formatPoints(n)}` : n < 0 ? `−${formatPoints(-n)}` : "0";
}

const dateTimeFormat = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short" });

/** An API timestamp in the browser's time zone, such as "Dec 1, 2026, 9:30 AM". */
export function formatOccurredAt(iso: string): string {
  return dateTimeFormat.format(new Date(iso));
}

function pad(n: number, width = 2): string {
  return String(n).padStart(width, "0");
}

/** A Date as a datetime-local input value (local wall time, to the minute). */
export function toLocalInputValue(d: Date): string {
  return (
    `${pad(d.getFullYear(), 4)}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}`
  );
}

/**
 * A datetime-local value as ISO 8601 with the local UTC offset, such as
 * "2026-12-01T09:30:00-05:00". The API rejects naive times, and keeping the user's wall time
 * with its offset (rather than converting to Z) keeps the value recognisable in the request.
 * The offset is the one in force on that date, so a summer date gets daylight time. Null if
 * the value isn't a valid date and time.
 */
export function localInputToIso(value: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
  if (!match) return null;
  const [y, mo, d, h, mi] = match.slice(1).map(Number);
  const date = new Date(y, mo - 1, d, h, mi);
  if (Number.isNaN(date.getTime())) return null;
  // Built from the Date, not the input, so a time skipped by a DST change becomes a real one.
  const offset = -date.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  const abs = Math.abs(offset);
  return `${toLocalInputValue(date)}:00${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
}

/** Ids of events whose reversal is among `events`, i.e. the ones already undone. */
export function undoneEventIds(events: LedgerEventRead[]): Set<number> {
  const ids = new Set<number>();
  for (const e of events) {
    if (e.reverses_event_id !== null) ids.add(e.reverses_event_id);
  }
  return ids;
}

/** A short description of an event for confirmations and button labels. */
export function describeEvent(e: LedgerEventRead): string {
  return `${EVENT_KIND_LABEL[e.kind].toLowerCase()} of ${formatSignedPoints(e.points)} on ${formatOccurredAt(e.occurred_at)}`;
}

export function isTransferLeg(e: LedgerEventRead): boolean {
  return e.kind === "transfer_in" || e.kind === "transfer_out";
}

/** The id in the URL, or null if it can't be an account id, so no request is made for it. */
export function parseAccountId(param: string | undefined): number | null {
  if (!param || !/^[1-9]\d*$/.test(param)) return null;
  const id = Number(param);
  return Number.isSafeInteger(id) ? id : null;
}
