import { useId, type ReactNode } from "react";
import { API_DOCS_URL, USE_SAMPLE } from "../api/client";
import { usePrograms, type ProgramRead } from "../api/programs";
import { KIND_LABEL, expiryRuleText } from "../lib/programDisplay";
import "../styles/programs.css";

/* Requires a <QueryClientProvider> above it. */

function ProgramsTable({ programs }: { programs: ProgramRead[] }) {
  const captionId = useId();

  return (
    // Focusable so keyboard users can scroll the table sideways on a narrow screen.
    <div className="point-pilot-table-wrap" tabIndex={0} role="region" aria-labelledby={captionId}>
      <table className="point-pilot-table">
        <caption id={captionId}>
          {programs.length} {programs.length === 1 ? "program" : "programs"}, by name
        </caption>
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">Kind</th>
            <th scope="col">Currency</th>
            <th scope="col">Expiry rule</th>
          </tr>
        </thead>
        <tbody>
          {/* Server order (by name) is kept as is. */}
          {programs.map((p) => (
            <tr key={p.id}>
              <th scope="row">{p.name}</th>
              <td>{KIND_LABEL[p.kind]}</td>
              <td>{p.currency_name}</td>
              <td className={p.expiry_rule ? undefined : "point-pilot-muted"}>
                {expiryRuleText(p.expiry_rule)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function ProgramsPage() {
  const programs = usePrograms();

  let body: ReactNode;
  if (programs.isPending) {
    body = (
      <div className="point-pilot-state" aria-busy="true">
        Loading programs…
      </div>
    );
  } else if (programs.data === undefined) {
    // Only a failed first load gets the full error screen; see refreshError for refetches.
    body = (
      <div className="point-pilot-state" role="alert">
        <b>Couldn't load the programs.</b>
        <span>Check that the API is running, then try again.</span>
        <button type="button" className="point-pilot-link" onClick={() => programs.refetch()}>
          Try again
        </button>
      </div>
    );
  } else if (programs.data.length === 0) {
    body = (
      <div className="point-pilot-state">
        <b>No programs yet.</b>
        <span>
          There's no form for this yet. Add one with <code>POST /pointpilot/programs</code> from
          the{" "}
          <a className="point-pilot-link" href={API_DOCS_URL}>
            API docs
          </a>
          .
        </span>
      </div>
    );
  } else {
    body = (
      <>
        <ProgramsTable programs={programs.data} />
        {USE_SAMPLE && <p className="point-pilot-note">Sample data.</p>}
      </>
    );
  }

  // As on the dashboard: a failed refetch keeps the last good list and says it may be stale.
  const refreshError = programs.isError && programs.data !== undefined && (
    <p className="point-pilot-refresh" role="alert">
      Couldn't refresh the programs; showing the last ones loaded.{" "}
      <button type="button" className="point-pilot-link" onClick={() => programs.refetch()}>
        Try again
      </button>
    </p>
  );

  return (
    <>
      <title>Programs · Point Pilot</title>
      <header className="point-pilot-header">
        {/* tabIndex so AppLayout can move focus here after a navigation. */}
        <h1 className="point-pilot-page-title" tabIndex={-1}>
          Programs
        </h1>
        <p className="point-pilot-sub">
          Every loyalty program on file, whether or not you hold an account in it.
        </p>
      </header>
      {refreshError}
      {body}
    </>
  );
}
