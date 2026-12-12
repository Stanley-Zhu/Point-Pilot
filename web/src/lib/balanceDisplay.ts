import type { AccountBalance, ProgramKind } from "../api/balances";

const DAY_MS = 86_400_000;
const nf = new Intl.NumberFormat("en-US");

export const KIND_LABEL: Record<ProgramKind, string> = {
  bank: "Bank",
  hotel: "Hotel",
  airline: "Airline",
  other: "Other",
};

export function formatPoints(n: number): string {
  return nf.format(n);
}

export function formatAccountCount(n: number): string {
  return `${nf.format(n)} ${n === 1 ? "account" : "accounts"}`;
}

export function isClosed(a: AccountBalance): boolean {
  return a.status !== "active";
}

/**
 * Whole days from `today` (local calendar date) to a YYYY-MM-DD date.
 *
 * Both sides are reduced to UTC midnight of their calendar date. Parsing "YYYY-MM-DD" with
 * `new Date()` would give UTC midnight, which is the previous evening west of UTC, and
 * subtracting a local timestamp would also pick up the time of day and DST shifts.
 */
export function daysUntil(isoDate: string, today: Date): number {
  const [y, m, d] = isoDate.split("-").map(Number);
  const target = Date.UTC(y, m - 1, d);
  const start = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((target - start) / DAY_MS);
}

export interface Tag {
  text: string;
  warn: boolean;
}

/**
 * Shown within 90 days so there is time to earn or burn; a warning within 30. A past date
 * usually means the expiry on file is stale, so it asks for a check rather than assuming loss.
 */
export function expiryTag(a: AccountBalance, today: Date = new Date()): Tag | null {
  if (!a.expires_at) return null;

  const days = daysUntil(a.expires_at, today);
  const rule = a.expiry_rule ? ` (${a.expiry_rule})` : "";
  if (days < 0) {
    // A closed account's expiry date passing is expected, so there is nothing to verify.
    if (isClosed(a)) return null;
    return { text: `Past expiry date${rule}. Verify this balance.`, warn: true };
  }
  if (days > 90) return null;

  const when =
    days === 0 ? "Expires today" : `Expires in ${days} ${days === 1 ? "day" : "days"}`;
  return { text: `${when}${rule}`, warn: days <= 30 };
}

/**
 * Open accounts first, then most points first. Closed accounts go last so they don't crowd
 * out live balances, but stay listed so points left in one aren't hidden.
 */
export function sortAccounts(accounts: AccountBalance[]): AccountBalance[] {
  return [...accounts].sort(
    (a, b) =>
      Number(isClosed(a)) - Number(isClosed(b)) ||
      b.points - a.points ||
      a.program_name.localeCompare(b.program_name) ||
      a.account_id - b.account_id
  );
}

export function totalPoints(accounts: AccountBalance[]): number {
  return accounts.reduce((sum, a) => sum + a.points, 0);
}
