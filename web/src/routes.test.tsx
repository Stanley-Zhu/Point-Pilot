// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { usePrograms } from "./api/programs";
import { routes } from "./routes";

// Wrapped so one test can make the Programs page throw; every other test gets the real hook.
vi.mock("./api/programs", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api/programs")>();
  return { ...actual, usePrograms: vi.fn(actual.usePrograms) };
});

let renderCount = 0;

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // ScrollRestoration saves positions by location key for the whole module, and a memory
  // router's first entry is always keyed "default"; a unique key stops tests sharing them.
  renderCount += 1;
  const initialEntry = { pathname: path, key: `test-${renderCount}` };
  const router = createMemoryRouter(routes, { initialEntries: [initialEntry] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
  return { router };
}

function makeProgramsPageThrow() {
  vi.mocked(usePrograms).mockImplementation(() => {
    throw new Error("Programs page broke");
  });
  // React and the router both log a caught render error; it's expected here.
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(console, "warn").mockImplementation(() => {});
}

function setScrollY(y: number) {
  Object.defineProperty(window, "scrollY", { value: y, configurable: true });
}

beforeEach(() => {
  // Routing is under test, not data: every page stays in its loading state.
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  // jsdom doesn't implement scrolling; ScrollRestoration calls it.
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  setScrollY(0);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.mocked(usePrograms).mockReset();
});

describe("routes", () => {
  it("renders the dashboard at /", () => {
    renderAt("/");

    expect(screen.getByText("Loading balances…")).toBeTruthy();
  });

  it("renders the Programs page at /programs", () => {
    renderAt("/programs");

    expect(screen.getByRole("heading", { level: 1, name: "Programs" })).toBeTruthy();
  });

  it("renders an account's ledger at /accounts/:accountId", () => {
    renderAt("/accounts/1");

    expect(screen.getByRole("heading", { level: 1, name: "Account ledger" })).toBeTruthy();
  });

  it("renders the Review page at /review", () => {
    renderAt("/review");

    expect(screen.getByRole("heading", { level: 1, name: "Review queue" })).toBeTruthy();
  });

  it("marks the Review nav link as the current page on /review", () => {
    renderAt("/review");

    expect(screen.getByRole("link", { name: "Review" }).getAttribute("aria-current")).toBe("page");
  });

  it("renders not found with a link home for an unknown path", () => {
    renderAt("/no-such-page");

    expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Back to the dashboard" }).getAttribute("href")).toBe("/");
  });

  it("styles the not found heading as a page title", () => {
    renderAt("/no-such-page");

    const heading = screen.getByRole("heading", { level: 1, name: "Page not found" });
    expect(heading.className).toBe("point-pilot-page-title");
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

  it("retitles the document after navigating from the nav", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(document.title).toBe("Programs · Point Pilot");
  });

  it("navigates to the Programs page from the nav", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(screen.getByText("Loading programs…")).toBeTruthy();
  });

  it("does not move focus on first load", () => {
    renderAt("/");

    expect(document.activeElement).toBe(document.body);
  });

  it("does not scroll away from the top on first load", () => {
    renderAt("/");

    // ScrollRestoration resets to the top on mount, which is where a fresh page already is.
    for (const call of vi.mocked(window.scrollTo).mock.calls) {
      expect(call).toEqual([0, 0]);
    }
  });

  it("moves focus to the new page's h1 after navigating from the nav", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1, name: "Programs" }));
  });

  it("moves focus to the not found h1 after navigating to an unknown path", async () => {
    const { router } = renderAt("/");

    await act(() => router.navigate("/no-such-page"));

    expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1, name: "Page not found" }));
  });

  it("scrolls to the top after navigating from the nav", () => {
    renderAt("/");
    setScrollY(500);
    vi.mocked(window.scrollTo).mockClear();

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(window.scrollTo).toHaveBeenCalledWith(0, 0);
  });

  it("restores the scroll position on Back", async () => {
    const { router } = renderAt("/");
    setScrollY(500);
    fireEvent.click(screen.getByRole("link", { name: "Programs" }));
    setScrollY(0);
    vi.mocked(window.scrollTo).mockClear();

    await act(() => router.navigate(-1));

    expect(window.scrollTo).toHaveBeenCalledWith(0, 500);
  });

  it("shows the error screen inside the layout when a page throws", () => {
    makeProgramsPageThrow();
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(screen.getByRole("heading", { level: 1, name: "Something went wrong" })).toBeTruthy();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeTruthy();
  });

  it("moves focus to the error screen's h1 when a page throws after navigating", () => {
    makeProgramsPageThrow();
    renderAt("/");

    fireEvent.click(screen.getByRole("link", { name: "Programs" }));

    expect(document.activeElement).toBe(
      screen.getByRole("heading", { level: 1, name: "Something went wrong" })
    );
  });

  it("leaves the error screen from the nav", () => {
    makeProgramsPageThrow();
    renderAt("/programs");

    fireEvent.click(screen.getByRole("link", { name: "Dashboard" }));

    expect(screen.getByText("Loading balances…")).toBeTruthy();
  });
});
