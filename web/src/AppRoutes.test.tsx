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
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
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

  it("navigates to the Programs page from the nav", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(screen.getByText("Loading programs…")).toBeTruthy();
  });
});
