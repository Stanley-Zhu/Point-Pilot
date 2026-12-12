import type { BalancesRead } from "./balances";

/** A YYYY-MM-DD date `days` from today, so the sample expiry tags always show. */
function dateFromToday(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${mm}-${dd}`;
}

/** Sample GET /balances response for VITE_USE_SAMPLE=true, in the API's real shape. */
export function sampleBalances(): BalancesRead {
  return {
    accounts: [
      {
        account_id: 1,
        program_id: 1,
        program_name: "Chase Ultimate Rewards",
        program_kind: "bank",
        currency_name: "points",
        member_ref: "4821",
        status: "active",
        expires_at: null,
        expiry_rule: null,
        points: 84200,
      },
      {
        account_id: 2,
        program_id: 2,
        program_name: "Marriott Bonvoy",
        program_kind: "hotel",
        currency_name: "points",
        member_ref: null,
        status: "active",
        expires_at: dateFromToday(60),
        expiry_rule: "24 months of inactivity",
        points: 31000,
      },
      {
        account_id: 3,
        program_id: 3,
        program_name: "United MileagePlus",
        program_kind: "airline",
        currency_name: "miles",
        member_ref: "0937",
        status: "active",
        expires_at: dateFromToday(24),
        expiry_rule: "18 months of inactivity",
        points: 42650,
      },
      {
        account_id: 4,
        program_id: 4,
        program_name: "World of Hyatt",
        program_kind: "hotel",
        currency_name: "points",
        member_ref: null,
        status: "active",
        expires_at: null,
        expiry_rule: null,
        points: -1500,
      },
      {
        account_id: 5,
        program_id: 5,
        program_name: "Delta SkyMiles",
        program_kind: "airline",
        currency_name: "miles",
        member_ref: null,
        status: "closed",
        expires_at: null,
        expiry_rule: null,
        points: 9800,
      },
    ],
  };
}
