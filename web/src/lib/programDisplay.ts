import type { ProgramKind } from "../api/programs";

export const KIND_LABEL: Record<ProgramKind, string> = {
  bank: "Bank",
  hotel: "Hotel",
  airline: "Airline",
  other: "Other",
};

export const NO_EXPIRY_RULE = "No expiry rule on file";

/** Null means nobody recorded a rule, not that the points never expire, so say exactly that. */
export function expiryRuleText(rule: string | null): string {
  return rule ?? NO_EXPIRY_RULE;
}
