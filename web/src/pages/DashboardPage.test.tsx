// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AccountBalance } from "../api/balances";
import DashboardPage from "./DashboardPage";

function renderPage() {
  // No retries, so a failed request shows the error state straight away.
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DashboardPage />
    </QueryClientProvider>
  );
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

  it("explains how to add accounts when there are none", async () => {
    mockFetchJson({ accounts: [] });

    renderPage();

    expect(await screen.findByText("No accounts yet.")).toBeTruthy();
    expect(screen.getByText("POST /accounts")).toBeTruthy();
  });

  it("shows the point total, account count and a card per account", async () => {
    mockFetchJson({
      accounts: [
        createAccount({ account_id: 1, points: 84200 }),
        createAccount({
          account_id: 2,
          program_name: "United MileagePlus",
          program_kind: "airline",
          currency_name: "miles",
          status: "closed",
          points: 800,
        }),
      ],
    });

    renderPage();

    expect(await screen.findByText("85,000")).toBeTruthy();
    expect(screen.getByText(/Across 2 accounts \(1 closed\)/)).toBeTruthy();
    expect(screen.getByText("United MileagePlus")).toBeTruthy();
    expect(screen.getByText("Closed")).toBeTruthy();
  });

  it("flags a negative balance instead of hiding it", async () => {
    mockFetchJson({ accounts: [createAccount({ points: -1500 })] });

    renderPage();

    expect(await screen.findByText(/Negative balance/)).toBeTruthy();
  });
});
