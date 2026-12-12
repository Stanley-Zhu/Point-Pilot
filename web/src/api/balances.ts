import { useQuery } from "@tanstack/react-query";
import { USE_SAMPLE, getJson } from "./client";
import type { ProgramKind } from "./programs";

/* Mirrors api/app/schemas/balance.py (AccountBalance, BalancesRead). Fields stay snake_case,
 * as the API sends them, so there is no mapping layer to drift out of sync. */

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

export async function fetchBalances(): Promise<BalancesRead> {
  if (USE_SAMPLE) {
    // Dynamic import keeps the sample data out of the main bundle when it isn't used.
    const { sampleBalances } = await import("./sampleBalances");
    return sampleBalances();
  }

  return getJson<BalancesRead>("/balances");
}

export function useBalances() {
  return useQuery({ queryKey: ["balances"], queryFn: fetchBalances });
}
