import { NavLink, Outlet } from "react-router";
import "../styles/layout.css";

function navClass({ isActive }: { isActive: boolean }): string {
  return `point-pilot-nav-link${isActive ? " point-pilot-nav-link-active" : ""}`;
}

/** The frame every page renders inside: brand, top nav, then the page in <main>. */
export default function AppLayout() {
  return (
    <div className="point-pilot">
      <header className="point-pilot-bar">
        <nav className="point-pilot-nav" aria-label="Main">
          <span className="point-pilot-brand">Point Pilot</span>
          <ul>
            <li>
              {/* `end` so Dashboard isn't also active on every other path under "/". */}
              <NavLink to="/" end className={navClass}>
                Dashboard
              </NavLink>
            </li>
            <li>
              <NavLink to="/programs" className={navClass}>
                Programs
              </NavLink>
            </li>
          </ul>
        </nav>
      </header>
      <main className="point-pilot-main">
        <Outlet />
      </main>
    </div>
  );
}
