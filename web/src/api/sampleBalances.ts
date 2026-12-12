import type { AccountBalance, AccountStatus, BalancesRead } from "./balances";
import { sampleProgram } from "./samplePrograms";

/** A YYYY-MM-DD date `days` from today, so the sample expiry tags always show. */
function dateFromToday(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${mm}-${dd}`;
}

interface SampleAccount {
  account_id: number;
  program_id: number;
  member_ref: string | null;
  status: AccountStatus;
  expires_at: string | null;
  points: number;
}

// The program fields come from the sample programs, as the API joins them from programs.
function withProgram(account: SampleAccount): AccountBalance {
  const program = sampleProgram(account.program_id);
  return {
    ...account,
    program_name: program.name,
    program_kind: program.kind,
    currency_name: program.currency_name,
    expiry_rule: program.expiry_rule,
  };
}

/** Sample GET /pointpilot/balances response for VITE_USE_SAMPLE=true, in the API's real shape. */
export function sampleBalances(): BalancesRead {
  const accounts: SampleAccount[] = [
    {
      account_id: 1,
      program_id: 1,
      member_ref: "4821",
      status: "active",
      expires_at: null,
      points: 84200,
    },
    {
      account_id: 2,
      program_id: 2,
      member_ref: null,
      status: "active",
      expires_at: dateFromToday(60),
      points: 31000,
    },
    {
      account_id: 3,
      program_id: 3,
      member_ref: "0937",
      status: "active",
      expires_at: dateFromToday(24),
      points: 42650,
    },
    {
      account_id: 4,
      program_id: 4,
      member_ref: null,
      status: "active",
      expires_at: null,
      points: -1500,
    },
    {
      account_id: 5,
      program_id: 5,
      member_ref: null,
      status: "closed",
      expires_at: null,
      points: 9800,
    },
  ];
  return { accounts: accounts.map(withProgram) };
}
