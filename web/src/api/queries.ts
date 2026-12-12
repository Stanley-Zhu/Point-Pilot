/* TanStack Query hooks for the read endpoints. */

import { useQuery } from "@tanstack/react-query";
import { api } from "./client";
import { SAMPLE } from "./sample";
import type { AccountRead, BalancesRead, ProgramRead } from "./types";

/** Renders built-in sample data with no backend; see .env.example. */
export const USE_SAMPLE: boolean = import.meta.env.VITE_USE_SAMPLE === "true";

// One place for keys so mutations can invalidate what they affect. Adding an account or a
// ledger event changes balances too, so those mutations should invalidate both.
export const queryKeys = {
  balances: ["balances"] as const,
  programs: ["programs"] as const,
  accounts: ["accounts"] as const,
};

export function useBalances() {
  return useQuery({
    queryKey: queryKeys.balances,
    queryFn: () =>
      USE_SAMPLE ? Promise.resolve(SAMPLE.balances) : api.get<BalancesRead>("/balances"),
  });
}

export function usePrograms() {
  return useQuery({
    queryKey: queryKeys.programs,
    queryFn: () =>
      USE_SAMPLE ? Promise.resolve(SAMPLE.programs) : api.get<ProgramRead[]>("/programs"),
  });
}

export function useAccounts() {
  return useQuery({
    queryKey: queryKeys.accounts,
    queryFn: () =>
      USE_SAMPLE ? Promise.resolve(SAMPLE.accounts) : api.get<AccountRead[]>("/accounts"),
  });
}
