import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
import "../styles/layout.css";

function navClass({ isActive }: { isActive: boolean }): string {
  return `point-pilot-nav-link${isActive ? " point-pilot-nav-link-active" : ""}`;
}

/** The frame every page renders inside: brand, top nav, then the page in <main>. */
export default function AppLayout() {
  const { pathname } = useLocation();
  const mainRef = useRef<HTMLElement>(null);
  const lastPathname = useRef(pathname);

  // A client-side navigation swaps the page silently: nothing tells a screen reader, and focus
  // stays on the link that was clicked. Moving focus to <main> announces the new page and starts
  // the Tab order there. Comparing with the last pathname, rather than skipping the first run,
  // also leaves the first load alone under StrictMode, which runs effects twice on mount.
  useEffect(() => {
    if (pathname === lastPathname.current) return;
    lastPathname.current = pathname;
    mainRef.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [pathname]);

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
      <main className="point-pilot-main" ref={mainRef} tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
