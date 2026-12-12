import { useMemo, type ReactNode } from "react";
import { USE_SAMPLE, useBalances } from "../api/queries";
import type { AccountBalance, ProgramKind } from "../api/types";
import "../styles/dashboard.css";

/* Point Pilot dashboard: one card per account from GET /balances.
 * Requires a <QueryClientProvider> above it (TanStack Query v5). */

/* ----------------------------- Formatting ----------------------------- */

const DAY_MS = 86_400_000;
const nf = new Intl.NumberFormat("en-US");

const KIND_LABEL: Record<ProgramKind, string> = {
  bank: "Bank",
  hotel: "Hotel",
  airline: "Airline",
  other: "Other",
};

interface Tag {
  text: string;
  warn: boolean;
}

/** Whole days from today to a "YYYY-MM-DD" date, both read as local calendar days. */
function daysUntil(isoDate: string, today = new Date()): number {
  // new Date("YYYY-MM-DD") parses as UTC midnight, which is the previous day in US time zones.
  const [y, m, d] = isoDate.split("-").map(Number);
  const target = new Date(y, m - 1, d);
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  // Rounded, because a DST change makes the gap between midnights 23 or 25 hours.
  return Math.round((target.getTime() - start.getTime()) / DAY_MS);
}

/** 90 days to show, 30 days to warn. */
function expiryTag(a: AccountBalance): Tag | null {
  // A closed account can't be kept alive by activity, so a countdown would only be noise.
  if (a.status === "closed" || !a.expires_at) return null;

  const days = daysUntil(a.expires_at);
  // A malformed date gives NaN, which would otherwise slip past every comparison below.
  if (!Number.isFinite(days)) return null;
  if (days < 0) {
    return { text: "Past expiry date. Verify this balance.", warn: true };
  }
  if (days > 90) return null;

  const rule = a.expiry_rule ? ` (${a.expiry_rule})` : "";
  const when =
    days === 0 ? "Expires today" : `Expires in ${days} ${days === 1 ? "day" : "days"}`;
  return { text: `${when}${rule}`, warn: days <= 30 };
}

/** Active first, then most points, then by name. account_id keeps the order stable. */
function sortAccounts(accounts: AccountBalance[]): AccountBalance[] {
  return [...accounts].sort(
    (a, b) =>
      Number(a.status === "closed") - Number(b.status === "closed") ||
      b.points - a.points ||
      a.program_name.localeCompare(b.program_name) ||
      a.account_id - b.account_id
  );
}

/* ----------------------------- Components ----------------------------- */

function PortfolioHeader({ accounts }: { accounts: AccountBalance[] }) {
  const active = accounts.filter((a) => a.status === "active");
  const closed = accounts.length - active.length;
  const totalPoints = active.reduce((sum, a) => sum + a.points, 0);

  return (
    <header className="point-pilot-header">
      <h1>Total points</h1>
      <div className="point-pilot-total">{nf.format(totalPoints)}</div>
      <p className="point-pilot-sub">
        Across {active.length} active {active.length === 1 ? "account" : "accounts"}
        {closed > 0 && `. ${closed} closed, left out of the total`}.
      </p>
      <p className="point-pilot-sub">Portfolio value comes once valuations exist.</p>
    </header>
  );
}

function BalanceCard({ account }: { account: AccountBalance }) {
  const expiry = expiryTag(account);

  return (
    <article className="point-pilot-card">
      <div className="point-pilot-top">
        <span className="point-pilot-name">{account.program_name}</span>
        <span className="point-pilot-kind">{KIND_LABEL[account.program_kind]}</span>
      </div>

      <div className="point-pilot-pts">
        {nf.format(account.points)}
        <small>{account.currency_name}</small>
      </div>

      {account.member_ref && (
        <div className="point-pilot-meta">
          <span>•••• {account.member_ref}</span>
        </div>
      )}

      {account.status === "closed" && <span className="point-pilot-tag">Closed</span>}
      {account.points < 0 && (
        <span className="point-pilot-tag point-pilot-warn">
          Negative balance. Check this account's ledger.
        </span>
      )}
      {expiry && (
        <span className={`point-pilot-tag${expiry.warn ? " point-pilot-warn" : ""}`}>
          {expiry.text}
        </span>
      )}
    </article>
  );
}

/* ----------------------------- Page ----------------------------------- */

export default function DashboardPage() {
  const balances = useBalances();

  const accounts = useMemo(
    () => sortAccounts(balances.data?.accounts ?? []),
    [balances.data]
  );

  let body: ReactNode;
  if (balances.isPending) {
    body = (
      <div className="point-pilot-state" aria-busy="true">
        Loading balances…
      </div>
    );
  } else if (balances.isError) {
    body = (
      <div className="point-pilot-state" role="alert">
        <b>Couldn't load your balances.</b>
        <span>Check that the API is running, then try again.</span>
        <button type="button" className="point-pilot-link" onClick={() => balances.refetch()}>
          Try again
        </button>
      </div>
    );
  } else if (accounts.length === 0) {
    body = (
      <div className="point-pilot-state">
        <b>No accounts yet.</b>
        <span>Add a program and an account in it to get started.</span>
        <span>Until the Programs page lands, use POST /programs and then POST /accounts.</span>
      </div>
    );
  } else {
    body = (
      <>
        <PortfolioHeader accounts={accounts} />
        <section className="point-pilot-grid" aria-label="Balance cards">
          {accounts.map((a) => (
            <BalanceCard key={a.account_id} account={a} />
          ))}
        </section>
        <p className="point-pilot-note">
          {USE_SAMPLE && "Sample data. "}
          Each balance is the sum of its account's ledger events. Closed accounts stay listed
          so points left in them aren't hidden.
        </p>
      </>
    );
  }

  return (
    <div className="point-pilot">
      <main className="point-pilot-main">{body}</main>
    </div>
  );
}
