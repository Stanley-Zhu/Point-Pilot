// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProgramRead } from "../api/programs";
import ProgramsPage from "./ProgramsPage";

function renderPage() {
  // No retries, so a failed request shows the error state straight away.
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ProgramsPage />
    </QueryClientProvider>
  );
  return { client };
}

function createProgram(overrides: Partial<ProgramRead> = {}): ProgramRead {
  return {
    id: 1,
    name: "Chase Ultimate Rewards",
    kind: "bank",
    currency_name: "points",
    expiry_rule: null,
    ...overrides,
  };
}

function mockFetchJson(body: unknown, status = 200) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function bodyRowNames(): string[] {
  const [, body] = screen.getAllByRole("rowgroup");
  return within(body)
    .getAllByRole("rowheader")
    .map((cell) => cell.textContent ?? "");
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ProgramsPage", () => {
  it("shows a loading state while programs are in flight", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));

    renderPage();

    expect(screen.getByText("Loading programs…")).toBeTruthy();
  });

  it("requests the programs under the /pointpilot prefix the dev proxy forwards", async () => {
    const fetchMock = mockFetchJson([]);

    renderPage();

    await vi.waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/pointpilot/programs", expect.anything())
    );
  });

  it("shows an error with a retry button when the request fails", async () => {
    mockFetchJson({ detail: "boom" }, 500);

    renderPage();

    expect(await screen.findByText("Couldn't load the programs.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("refetches when retry is clicked", async () => {
    const fetchMock = mockFetchJson({ detail: "boom" }, 500);
    renderPage();
    const retry = await screen.findByRole("button", { name: "Try again" });

    fireEvent.click(retry);

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });

  it("keeps the table and offers a retry when a background refresh fails", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify([createProgram()])))
      .mockResolvedValue(new Response(JSON.stringify({ detail: "boom" }), { status: 500 }));
    vi.stubGlobal("fetch", fetchMock);
    const { client } = renderPage();
    await screen.findByText("Chase Ultimate Rewards");

    await client.refetchQueries({ queryKey: ["programs"] });

    expect(await screen.findByText(/Couldn't refresh the programs/)).toBeTruthy();
    expect(screen.getByText("Chase Ultimate Rewards")).toBeTruthy();
  });

  it("explains how to add programs when there are none", async () => {
    mockFetchJson([]);

    renderPage();

    expect(await screen.findByText("No programs yet.")).toBeTruthy();
    expect(screen.getByText("POST /pointpilot/programs")).toBeTruthy();
  });

  it("links the empty state to the API docs under /pointpilot", async () => {
    mockFetchJson([]);

    renderPage();

    const link = await screen.findByRole("link", { name: "API docs" });
    expect(link.getAttribute("href")).toBe("/pointpilot/docs");
  });

  it("shows a table row per program with its kind label, currency and expiry rule", async () => {
    mockFetchJson([
      createProgram({
        id: 3,
        name: "United MileagePlus",
        kind: "airline",
        currency_name: "miles",
        expiry_rule: "18 months of inactivity",
      }),
    ]);

    renderPage();

    const row = (await screen.findByRole("rowheader", { name: "United MileagePlus" })).closest("tr")!;
    expect(within(row).getByText("Airline")).toBeTruthy();
    expect(within(row).getByText("miles")).toBeTruthy();
    expect(within(row).getByText("18 months of inactivity")).toBeTruthy();
  });

  it("captions the table with the program count", async () => {
    mockFetchJson([createProgram({ id: 1 }), createProgram({ id: 2, name: "Delta SkyMiles" })]);

    renderPage();

    expect(await screen.findByRole("table", { name: "2 programs, by name" })).toBeTruthy();
  });

  it("says no expiry rule is on file when expiry_rule is null", async () => {
    mockFetchJson([createProgram({ expiry_rule: null })]);

    renderPage();

    expect(await screen.findByText("No expiry rule on file")).toBeTruthy();
  });

  it("keeps the server's order instead of re-sorting", async () => {
    mockFetchJson([
      createProgram({ id: 2, name: "World of Hyatt" }),
      createProgram({ id: 1, name: "Chase Ultimate Rewards" }),
    ]);

    renderPage();
    await screen.findByRole("table");

    expect(bodyRowNames()).toEqual(["World of Hyatt", "Chase Ultimate Rewards"]);
  });
});
