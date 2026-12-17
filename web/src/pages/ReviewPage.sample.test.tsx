// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { routes } from "../routes";

// Sample mode is read from the environment once, at import; this file runs as if it were set.
vi.mock("../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/client")>()),
  USE_SAMPLE: true,
}));

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}

beforeEach(() => {
  // Sample mode must not reach the API at all.
  vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("fetch called in sample mode"))));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ReviewPage with sample data", () => {
  it("explains the sample pending items without calling the API", async () => {
    renderAt("/review");

    const card = await screen.findByRole("article", { name: "Older balance for United MileagePlus" });
    expect(within(card).getByText(/^United MileagePlus reported 42,650 miles as of /)).toBeTruthy();
    expect(screen.getAllByRole("article")).toHaveLength(5);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("lists the choices but offers no buttons to resolve, as sample data is read only", async () => {
    renderAt("/review");

    const card = await screen.findByRole("article", { name: "Older balance for United MileagePlus" });
    expect(within(card).getByText("Include and correct history")).toBeTruthy();
    expect(within(card).queryAllByRole("button")).toHaveLength(0);
    expect(screen.getByText("Sample data is read only: resolving items needs the API.")).toBeTruthy();
  });

  it("shows the sample pending count in the nav", async () => {
    renderAt("/review");

    expect(await screen.findByRole("link", { name: "Review (5)" })).toBeTruthy();
  });

  it("shows the re-opened sample item back in the queue, with its undone earlier decision", async () => {
    renderAt("/review");

    const card = await screen.findByRole("article", { name: "Backdated earn on Marriott Bonvoy" });
    expect(within(card).getByText("Back in the queue")).toBeTruthy();
    const previous = within(card).getByRole("region", { name: "Previous decisions" });
    expect(previous.textContent).toMatch(
      /^Previous decisionsUndone Added as missing from the balance on .*\. It wrote 1 ledger event, since undone:Earn of \+2,000 points on Marriott Bonvoy, dated /
    );
    expect(within(card).queryAllByRole("button")).toHaveLength(0);
  });

  it("shows the sample decided items under All", async () => {
    renderAt("/review?status=all");

    const card = await screen.findByRole("article", { name: "Backdated expire on Delta SkyMiles" });
    expect(within(card).getByText("Nothing was saved.")).toBeTruthy();
  });
});
