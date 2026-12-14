// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AccountBalance } from "../api/balances";
import DashboardPage from "./DashboardPage";

function renderPage() {
  // No retries, so a failed request shows the error state straight away.
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      {/* The cards link to ledger pages, which needs a router. */}
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    </QueryClientProvider>
  );
  return { client };
}

function createAccount(overrides: Partial<AccountBalance> = {}): AccountBalance {
  return {
    account_id: 1,
    program_id: 1,
    program_name: "Chase Ultimate Rewards",
    program_kind: "bank",
    currency_name: "points",
    member_ref: null,
    status: "active",
    expires_at: null,
    expiry_rule: null,
    points: 1000,
    ...overrides,
  };
}

function mockFetchJson(body: unknown, status = 200) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DashboardPage", () => {
  it("shows a loading state while balances are in flight", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));

    renderPage();

    expect(screen.getByText("Loading balances…")).toBeTruthy();
  });

  it("requests the balances under the /api/v1 prefix the dev proxy forwards", async () => {
    const fetchMock = mockFetchJson({ accounts: [] });

    renderPage();

    await vi.waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/v1/balances", expect.anything())
    );
  });

  it("shows an error with a retry button when the request fails", async () => {
    mockFetchJson({ detail: "boom" }, 500);

    renderPage();

    expect(await screen.findByText("Couldn't load your balances.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("refetches when retry is clicked", async () => {
    const fetchMock = mockFetchJson({ detail: "boom" }, 500);
    renderPage();
    const retry = await screen.findByRole("button", { name: "Try again" });

    fireEvent.click(retry);

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });

  it("shows the page heading while balances are loading", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));

    renderPage();

    expect(screen.getByRole("heading", { level: 1, name: "Points and miles" })).toBeTruthy();
  });

  it("shows the page heading when the first load fails", async () => {
    mockFetchJson({ detail: "boom" }, 500);

    renderPage();

    await screen.findByText("Couldn't load your balances.");
    expect(screen.getByRole("heading", { level: 1, name: "Points and miles" })).toBeTruthy();
  });

  it("shows the page heading when there are no accounts", async () => {
    mockFetchJson({ accounts: [] });

    renderPage();

    await screen.findByText("No accounts yet.");
    expect(screen.getByRole("heading", { level: 1, name: "Points and miles" })).toBeTruthy();
  });

  it("explains how to add accounts when there are none", async () => {
    mockFetchJson({ accounts: [] });

    renderPage();

    expect(await screen.findByText("No accounts yet.")).toBeTruthy();
    expect(screen.getByText("POST /api/v1/accounts")).toBeTruthy();
  });

  it("links the empty state to the API docs under /api/v1", async () => {
    mockFetchJson({ accounts: [] });

    renderPage();

    const link = await screen.findByRole("link", { name: "API docs" });
    expect(link.getAttribute("href")).toBe("/api/v1/docs");
  });

  it("shows each account's points and currency on its card", async () => {
    mockFetchJson({
      accounts: [
        createAccount({ account_id: 1, points: 84200, currency_name: "points" }),
        createAccount({ account_id: 2, points: 800, currency_name: "miles" }),
      ],
    });

    renderPage();

    const cards = await screen.findAllByRole("article");
    expect(cards.map((c) => c.querySelector(".point-pilot-pts")?.textContent)).toEqual([
      "84,200points",
      "800miles",
    ]);
  });

  it("shows no combined points total", async () => {
    mockFetchJson({
      accounts: [
        createAccount({ account_id: 1, points: 84200, currency_name: "points" }),
        createAccount({ account_id: 2, points: 800, currency_name: "miles" }),
      ],
    });

    renderPage();

    await screen.findAllByRole("article");
    expect(screen.queryByText(/85,000/)).toBeNull();
  });

  it("counts accounts and says how many are closed", async () => {
    mockFetchJson({
      accounts: [
        createAccount({ account_id: 1 }),
        createAccount({ account_id: 2, status: "closed" }),
      ],
    });

    renderPage();

    expect(await screen.findByText("2 accounts (1 closed)")).toBeTruthy();
  });

  it("shows a card for each account", async () => {
    mockFetchJson({
      accounts: [
        createAccount({ account_id: 1, program_name: "Chase Ultimate Rewards" }),
        createAccount({ account_id: 2, program_name: "United MileagePlus" }),
      ],
    });

    renderPage();

    const cards = await screen.findAllByRole("article");
    expect(cards.map((c) => c.querySelector(".point-pilot-name")?.textContent)).toEqual([
      "Chase Ultimate Rewards",
      "United MileagePlus",
    ]);
  });

  it("marks a closed account as closed", async () => {
    mockFetchJson({ accounts: [createAccount({ status: "closed" })] });

    renderPage();

    expect(await screen.findByText("Closed")).toBeTruthy();
  });

  it("keeps the cards and offers a retry when a background refresh fails", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ accounts: [createAccount()] })))
      .mockResolvedValue(new Response(JSON.stringify({ detail: "boom" }), { status: 500 }));
    vi.stubGlobal("fetch", fetchMock);
    const { client } = renderPage();
    await screen.findByText("Chase Ultimate Rewards");

    await client.refetchQueries({ queryKey: ["balances"] });

    expect(await screen.findByText(/Couldn't refresh your balances/)).toBeTruthy();
    expect(screen.getByText("Chase Ultimate Rewards")).toBeTruthy();
  });

  it("flags a negative balance instead of hiding it", async () => {
    mockFetchJson({ accounts: [createAccount({ points: -1500 })] });

    renderPage();

    expect(await screen.findByText(/Negative balance/)).toBeTruthy();
  });

  it("links each card's program name to that account's ledger", async () => {
    mockFetchJson({ accounts: [createAccount({ account_id: 7, program_name: "United MileagePlus" })] });

    renderPage();

    const link = await screen.findByRole("link", { name: "United MileagePlus" });
    expect(link.getAttribute("href")).toBe("/accounts/7");
  });
});
