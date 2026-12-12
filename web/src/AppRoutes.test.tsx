// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AppRoutes from "./AppRoutes";

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  // Routing is under test, not data: every page stays in its loading state.
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  // jsdom doesn't implement scrolling; AppLayout scrolls to the top on navigation.
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("AppRoutes", () => {
  it("renders the dashboard at /", () => {
    renderAt("/");

    expect(screen.getByText("Loading balances…")).toBeTruthy();
  });

  it("renders the Programs page at /programs", () => {
    renderAt("/programs");

    expect(screen.getByRole("heading", { level: 1, name: "Programs" })).toBeTruthy();
  });

  it("renders not found with a link home for an unknown path", () => {
    renderAt("/no-such-page");

    expect(screen.getByRole("heading", { name: "Page not found" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Back to the dashboard" }).getAttribute("href")).toBe("/");
  });

  it("goes back to the dashboard from not found", () => {
    renderAt("/no-such-page");

    fireEvent.click(screen.getByRole("link", { name: "Back to the dashboard" }));

    expect(screen.getByText("Loading balances…")).toBeTruthy();
  });

  it("marks the Programs nav link as the current page on /programs", () => {
    renderAt("/programs");

    expect(screen.getByRole("link", { name: "Programs" }).getAttribute("aria-current")).toBe("page");
  });

  it("does not mark Dashboard as current on /programs", () => {
    renderAt("/programs");

    expect(screen.getByRole("link", { name: "Dashboard" }).getAttribute("aria-current")).toBeNull();
  });

  it("marks the Dashboard nav link as the current page on /", () => {
    renderAt("/");

    expect(screen.getByRole("link", { name: "Dashboard" }).getAttribute("aria-current")).toBe("page");
  });

  it("titles the document for the dashboard at /", () => {
    renderAt("/");

    expect(document.title).toBe("Dashboard · Point Pilot");
  });

  it("titles the document for the Programs page at /programs", () => {
    renderAt("/programs");

    expect(document.title).toBe("Programs · Point Pilot");
  });

  it("titles the document as not found for an unknown path", () => {
    renderAt("/no-such-page");

    expect(document.title).toBe("Page not found · Point Pilot");
  });

  it("does not move focus to main on first load", () => {
    renderAt("/");

    expect(document.activeElement).not.toBe(screen.getByRole("main"));
  });

  it("moves focus to main after navigating from the nav", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(document.activeElement).toBe(screen.getByRole("main"));
  });

  it("scrolls to the top after navigating from the nav", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(window.scrollTo).toHaveBeenCalledWith(0, 0);
  });

  it("navigates to the Programs page from the nav", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(screen.getByText("Loading programs…")).toBeTruthy();
  });
});
