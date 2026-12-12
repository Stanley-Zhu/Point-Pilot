/* Sample data for VITE_USE_SAMPLE=true, in the real snake_case API shape.
 * Programs and accounts are derived from the balances so the three stay consistent. */

import type { AccountBalance, AccountRead, BalancesRead, ProgramRead } from "./types";

/** A local "YYYY-MM-DD" date `days` from today, matching how the API sends expires_at. */
function isoDateFromToday(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

const accounts: AccountBalance[] = [
  {
    account_id: 1, program_id: 1, program_name: "Chase Ultimate Rewards", program_kind: "bank",
    currency_name: "points", member_ref: "4821", status: "active",
    expires_at: null, expiry_rule: null, points: 84200,
  },
  {
    account_id: 2, program_id: 2, program_name: "World of Hyatt", program_kind: "hotel",
    currency_name: "points", member_ref: null, status: "active",
    expires_at: null, expiry_rule: "24 months of inactivity", points: 18400,
  },
  {
    account_id: 3, program_id: 3, program_name: "United MileagePlus", program_kind: "airline",
    currency_name: "miles", member_ref: "0917", status: "active",
    expires_at: isoDateFromToday(24), expiry_rule: "12 months of inactivity", points: 42650,
  },
  {
    account_id: 4, program_id: 4, program_name: "Delta SkyMiles", program_kind: "airline",
    currency_name: "miles", member_ref: null, status: "active",
    expires_at: null, expiry_rule: "Miles don't expire", points: 9800,
  },
  {
    account_id: 5, program_id: 5, program_name: "Marriott Bonvoy", program_kind: "hotel",
    currency_name: "points", member_ref: "3306", status: "active",
    // 31-90 days out: the expiry tag shows, without the warning style.
    expires_at: isoDateFromToday(60), expiry_rule: "24 months of inactivity", points: 31000,
  },
  // A closed account with points left, so sample mode shows the closed-account path too.
  {
    account_id: 6, program_id: 6, program_name: "Amtrak Guest Rewards", program_kind: "other",
    currency_name: "points", member_ref: null, status: "closed",
    expires_at: null, expiry_rule: null, points: 1200,
  },
  // Below zero (say, a reversal posted before the earn), so sample mode shows the
  // negative-balance warning. The ledger allows it.
  {
    account_id: 7, program_id: 7, program_name: "Southwest Rapid Rewards", program_kind: "airline",
    currency_name: "points", member_ref: null, status: "active",
    expires_at: null, expiry_rule: "Points don't expire", points: -1500,
  },
];

const balances: BalancesRead = { accounts };

const programs: ProgramRead[] = accounts
  .map((a) => ({
    id: a.program_id,
    name: a.program_name,
    kind: a.program_kind,
    currency_name: a.currency_name,
    expiry_rule: a.expiry_rule,
  }))
  .sort((a, b) => a.name.localeCompare(b.name));

const accountReads: AccountRead[] = accounts.map((a) => ({
  id: a.account_id,
  program_id: a.program_id,
  member_ref: a.member_ref,
  status: a.status,
  expires_at: a.expires_at,
}));

export const SAMPLE = { balances, programs, accounts: accountReads };
