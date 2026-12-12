import { useLayoutEffect, useRef } from "react";
import { NavLink, Outlet, ScrollRestoration, useLocation } from "react-router";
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
  // stays on the link that was clicked. Moving focus to the page's <h1> announces the new page
  // by its short heading and starts the Tab order there; <main> is the fallback for a page
  // without one. Comparing with the last pathname, rather than skipping the first run, also
  // leaves the first load alone under StrictMode, which runs effects twice on mount. A layout
  // effect so focus has moved before the new page is painted. Scrolling is ScrollRestoration's.
  useLayoutEffect(() => {
    if (pathname === lastPathname.current) return;
    lastPathname.current = pathname;
    const main = mainRef.current;
    const target = main?.querySelector<HTMLElement>("h1") ?? main;
    target?.focus({ preventScroll: true });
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
      {/* Top of the page on a new navigation; the saved position on Back/Forward and reload. */}
      <ScrollRestoration />
    </div>
  );
}
