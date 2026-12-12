/* The API's JSON contract, mirrored by hand from the Pydantic schemas in api/app/schemas/.
 * Field names stay snake_case, as on the wire (DECISIONS.md, 2026-11), so a schema change
 * shows up here as a one-to-one edit. Python `date` fields arrive as ISO "YYYY-MM-DD" strings. */

/** Mirrors ProgramKind in api/app/schemas/program.py (and ck_programs_kind). */
export type ProgramKind = "bank" | "hotel" | "airline" | "other";

/** Mirrors ProgramCreate in api/app/schemas/program.py. */
export interface ProgramCreate {
  name: string;
  kind: ProgramKind;
  currency_name: string;
  expiry_rule?: string | null;
}

/** Mirrors ProgramRead in api/app/schemas/program.py. */
export interface ProgramRead {
  id: number;
  name: string;
  kind: ProgramKind;
  currency_name: string;
  expiry_rule: string | null;
}

/** Mirrors AccountStatus in api/app/schemas/account.py (and ck_accounts_status). */
export type AccountStatus = "active" | "closed";

/** Mirrors AccountCreate in api/app/schemas/account.py. */
export interface AccountCreate {
  program_id: number;
  /** Last 4 characters only; the API rejects anything longer. */
  member_ref?: string | null;
  expires_at?: string | null;
}

/** Mirrors AccountRead in api/app/schemas/account.py. */
export interface AccountRead {
  id: number;
  program_id: number;
  member_ref: string | null;
  status: AccountStatus;
  expires_at: string | null;
}

/** Mirrors AccountBalance in api/app/schemas/balance.py. */
export interface AccountBalance {
  account_id: number;
  program_id: number;
  program_name: string;
  program_kind: ProgramKind;
  currency_name: string;
  member_ref: string | null;
  status: AccountStatus;
  expires_at: string | null;
  expiry_rule: string | null;
  /** Can be negative: the ledger allows it. */
  points: number;
}

/** Mirrors BalancesRead in api/app/schemas/balance.py (GET /balances). */
export interface BalancesRead {
  accounts: AccountBalance[];
}
