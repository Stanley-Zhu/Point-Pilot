import { Link } from "react-router";

export default function NotFoundPage() {
  return (
    <>
      <title>Page not found · Point Pilot</title>
      <header className="point-pilot-header">
        {/* tabIndex so AppLayout can move focus here after a navigation. */}
        <h1 className="point-pilot-page-title" tabIndex={-1}>
          Page not found
        </h1>
      </header>
      <div className="point-pilot-state">
        <span>There's nothing at this address.</span>
        <Link to="/" className="point-pilot-link">
          Back to the dashboard
        </Link>
      </div>
    </>
  );
}
