import { useMemo, type ReactNode } from "react";
import { Link } from "react-router";
import { useBalances, type AccountBalance } from "../api/balances";
import { API_DOCS_URL, USE_SAMPLE } from "../api/client";
import {
  expiryTag,
  formatAccountCount,
  formatPoints,
  isClosed,
  sortAccounts,
} from "../lib/balanceDisplay";
import { KIND_LABEL } from "../lib/programDisplay";
import "../styles/dashboard.css";

/* Requires a <QueryClientProvider> and a router above it. */

// No points total: points may not be combinable across programs, so a sum across them
// doesn't measure anything. Each account's points are on its own card.
function AccountSummary({ accounts }: { accounts: AccountBalance[] }) {
  const closed = accounts.filter(isClosed).length;

  return (
    <p className="point-pilot-sub">
      {formatAccountCount(accounts.length)}
      {closed > 0 && ` (${closed} closed)`}
    </p>
  );
}

function BalanceCard({ account }: { account: AccountBalance }) {
  const closed = isClosed(account);
  const negative = account.points < 0;
  const tag = expiryTag(account);

  return (
    <article className={`point-pilot-card${closed ? " point-pilot-card-closed" : ""}`}>
      <div className="point-pilot-top">
        {/* The name, not the whole card, is the link, so the card's other text stays selectable. */}
        <Link to={`/accounts/${account.account_id}`} className="point-pilot-name">
          {account.program_name}
        </Link>
        <span className="point-pilot-kind">
          {KIND_LABEL[account.program_kind]}
          {closed && <span className="point-pilot-closed">Closed</span>}
        </span>
      </div>

      <div className={`point-pilot-pts${negative ? " point-pilot-neg" : ""}`}>
        {formatPoints(account.points)}
        <small>{account.currency_name}</small>
      </div>

      {account.member_ref && (
        <div className="point-pilot-member">Member ending {account.member_ref}</div>
      )}

      {negative && (
        <div className="point-pilot-tag point-pilot-warn">
          Negative balance. Check the ledger for a missing event.
        </div>
      )}
      {tag && (
        <div className={`point-pilot-tag${tag.warn ? " point-pilot-warn" : ""}`}>{tag.text}</div>
      )}
    </article>
  );
}

export default function DashboardPage() {
  const balances = useBalances();

  const accounts = useMemo(
    () => sortAccounts(balances.data?.accounts ?? []),
    [balances.data]
  );

  let summary: ReactNode = null;
  let body: ReactNode;
  if (balances.isPending) {
    body = (
      <div className="point-pilot-state" aria-busy="true">
        Loading balances…
      </div>
    );
  } else if (balances.data === undefined) {
    // Only a failed first load gets the full error screen; see refreshError for refetches.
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
        <span>
          There's no form for this yet. Add a program with <code>POST /api/v1/programs</code>,
          then an account with <code>POST /api/v1/accounts</code>, from the{" "}
          <a className="point-pilot-link" href={API_DOCS_URL}>
            API docs
          </a>
          .
        </span>
      </div>
    );
  } else {
    summary = <AccountSummary accounts={accounts} />;
    body = (
      <>
        <section className="point-pilot-grid" aria-label="Balance cards">
          {accounts.map((a) => (
            <BalanceCard key={a.account_id} account={a} />
          ))}
        </section>
        {USE_SAMPLE && <p className="point-pilot-note">Sample data.</p>}
      </>
    );
  }

  // A failed background refetch keeps the last good data on screen, which is still useful,
  // and says it may be stale instead of replacing the cards with the error screen.
  const refreshError = balances.isError && balances.data !== undefined && (
    <p className="point-pilot-refresh" role="alert">
      Couldn't refresh your balances; showing the last ones loaded.{" "}
      <button type="button" className="point-pilot-link" onClick={() => balances.refetch()}>
        Try again
      </button>
    </p>
  );

  // AppLayout supplies the page frame and <main>. The heading renders in every state, so the
  // page always has an <h1> for AppLayout to move focus to after a navigation.
  return (
    <>
      <title>Dashboard · Point Pilot</title>
      <header className="point-pilot-header">
        <h1 className="point-pilot-page-title" tabIndex={-1}>
          Points and miles
        </h1>
        {summary}
      </header>
      {refreshError}
      {body}
    </>
  );
}
