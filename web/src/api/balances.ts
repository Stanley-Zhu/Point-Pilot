import { useQuery } from "@tanstack/react-query";

/* Mirrors api/app/schemas/balance.py (AccountBalance, BalancesRead). Fields stay snake_case,
 * as the API sends them, so there is no mapping layer to drift out of sync. */

// Mirrors ProgramKind in api/app/schemas/program.py (ck_programs_kind).
export type ProgramKind = "bank" | "hotel" | "airline" | "other";

// Mirrors AccountStatus in api/app/schemas/account.py (ck_accounts_status).
export type AccountStatus = "active" | "closed";

export interface AccountBalance {
  account_id: number;
  program_id: number;
  program_name: string;
  program_kind: ProgramKind;
  currency_name: string;
  member_ref: string | null;
  status: AccountStatus;
  /** Calendar date as YYYY-MM-DD, not a timestamp. */
  expires_at: string | null;
  expiry_rule: string | null;
  /** Can be negative; the ledger allows it. */
  points: number;
}

export interface BalancesRead {
  accounts: AccountBalance[];
}

// Empty by default so requests stay same-origin and go through the Vite dev proxy. Setting it
// to another origin needs CORS on the API, which isn't set up yet; the browser blocks it.
const API_BASE: string = import.meta.env.VITE_API_URL ?? "";
export const USE_SAMPLE: boolean = import.meta.env.VITE_USE_SAMPLE === "true";

export async function fetchBalances(): Promise<BalancesRead> {
  if (USE_SAMPLE) {
    // Dynamic import keeps the sample data out of the main bundle when it isn't used.
    const { sampleBalances } = await import("./sampleBalances");
    return sampleBalances();
  }

  const res = await fetch(`${API_BASE}/balances`, {
    headers: { Accept: "application/json" },
  });
  if (!res.ok) throw new Error(`Request failed (${res.status}) for /balances`);
  return (await res.json()) as BalancesRead;
}

export function useBalances() {
  return useQuery({ queryKey: ["balances"], queryFn: fetchBalances });
}
