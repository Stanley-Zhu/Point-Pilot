import { Link } from "react-router";

export default function NotFoundPage() {
  return (
    <div className="point-pilot-state">
      <title>Page not found · Point Pilot</title>
      <h1 className="point-pilot-state-title">Page not found</h1>
      <span>There's nothing at this address.</span>
      <Link to="/" className="point-pilot-link">
        Back to the dashboard
      </Link>
    </div>
  );
}
