import { Link } from "react-router";
import "../styles/layout.css";

/** Shown inside the layout when a page throws while rendering. */
export function PageErrorPage() {
  return (
    <>
      <title>Something went wrong · Point Pilot</title>
      <header className="point-pilot-header">
        {/* tabIndex so AppLayout can move focus here after a navigation. */}
        <h1 className="point-pilot-page-title" tabIndex={-1}>
          Something went wrong
        </h1>
        <p className="point-pilot-sub">This page hit an error and couldn't be shown.</p>
      </header>
      <div className="point-pilot-state">
        <span>Try another page from the menu, or go back to the dashboard.</span>
        <Link to="/" className="point-pilot-link">
          Back to the dashboard
        </Link>
      </div>
    </>
  );
}

/** Shown in place of the whole app when the layout itself throws. */
export function RootErrorPage() {
  return (
    <div className="point-pilot">
      <main className="point-pilot-main">
        <title>Something went wrong · Point Pilot</title>
        <header className="point-pilot-header">
          <h1 className="point-pilot-page-title">Something went wrong</h1>
          <p className="point-pilot-sub">Point Pilot hit an error and couldn't be shown.</p>
        </header>
        {/* A plain link, not <Link>: a full reload starts the app over rather than re-rendering
            the layout that just failed. */}
        <a href="/" className="point-pilot-link">
          Reload Point Pilot
        </a>
      </main>
    </div>
  );
}
