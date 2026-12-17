// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AccountBalance } from "../api/balances";
import type { LedgerEventPage, LedgerEventRead } from "../api/ledgerEvents";
import type { EventReviewItem } from "../api/reviewItems";
import { routes } from "../routes";

let renderCount = 0;

// The real route table, so :accountId, the layout's focus handling and the dashboard link are real.
function renderAt(path: string) {
  // No retries, so a failed request shows the error state straight away.
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // A unique key so ScrollRestoration's saved positions aren't shared between tests.
  renderCount += 1;
  const router = createMemoryRouter(routes, {
    initialEntries: [{ pathname: path, key: `ledger-${renderCount}` }],
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
  return { client, router };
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
    points: 84200,
    ...overrides,
  };
}

function createEvent(overrides: Partial<LedgerEventRead> = {}): LedgerEventRead {
  return {
    id: 1,
    account_id: 1,
    kind: "earn",
    points: 5000,
    occurred_at: "2026-12-01T17:30:00Z",
    recorded_at: "2026-12-01T17:30:00Z",
    source: "manual",
    external_ref: null,
    note: null,
    transfer_group_id: null,
    reverses_event_id: null,
    snapshot_id: null,
    review_item_id: null,
    review_resolution_id: null,
    ...overrides,
  };
}

/** What POST .../events answers (202) when the event is dated at or before the latest snapshot. */
function createHeldItem(overrides: Partial<EventReviewItem> = {}): EventReviewItem {
  return {
    id: 7,
    kind: "event",
    status: "pending",
    created_at: "2026-12-14T17:00:00Z",
    accounts: [{ account_id: 1, program_id: 1, program_name: "Chase Ultimate Rewards", currency_name: "points" }],
    conflicts: [{ account_id: 1, snapshot_id: 101, points: 84200, balance_as_of: "2026-12-10T17:00:00Z" }],
    allowed_actions: ["missing", "already_counted", "dismiss"],
    resolution: null,
    previous_resolutions: [],
    request: { kind: "earn", points: 100, occurred_at: "2026-12-01T17:00:00Z", source: "manual", note: null },
    preview: { offsets: [] },
    ...overrides,
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

interface FakeApi {
  accounts?: AccountBalance[];
  /** Pages of events, keyed by the cursor that requests them ("" for the first page). */
  pages?: Record<string, LedgerEventPage>;
  eventsStatus?: number;
  /** The response to any POST. */
  post?: Response;
}

/** A fetch stub answering like the API, so a test only states what differs. */
function mockApi(api: FakeApi = {}) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") return api.post?.clone() ?? json({}, 201);
    if (url === "/api/v1/balances") return json({ accounts: api.accounts ?? [createAccount()] });
    // The nav's pending count.
    if (url.startsWith("/api/v1/review-items")) return json({ review_items: [], next_cursor: null });
    if (url.includes("/events")) {
      if (api.eventsStatus) return json({ detail: "Account 1 not found." }, api.eventsStatus);
      const cursor = new URL(url, "http://test").searchParams.get("cursor") ?? "";
      const pages = api.pages ?? { "": { events: [createEvent()], next_cursor: null } };
      return json(pages[cursor]);
    }
    return json({ detail: "Not Found" }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function onePage(...events: LedgerEventRead[]): Record<string, LedgerEventPage> {
  return { "": { events, next_cursor: null } };
}

function postCalls(fetchMock: ReturnType<typeof mockApi>) {
  return fetchMock.mock.calls.filter(([, init]) => init?.method === "POST");
}

function postedBody(fetchMock: ReturnType<typeof mockApi>): unknown {
  const [, init] = postCalls(fetchMock)[0];
  return JSON.parse(String(init?.body));
}

function getCallsTo(fetchMock: ReturnType<typeof mockApi>, prefix: string) {
  return fetchMock.mock.calls.filter(([url, init]) => init?.method !== "POST" && url.startsWith(prefix));
}

function fillForm(fields: { kind?: string; points: string; when?: string; note?: string }) {
  if (fields.kind) fireEvent.change(screen.getByLabelText("Kind"), { target: { value: fields.kind } });
  fireEvent.change(screen.getByLabelText(/^Points/), { target: { value: fields.points } });
  if (fields.when) {
    fireEvent.change(screen.getByLabelText("Date and time"), { target: { value: fields.when } });
  }
  if (fields.note) {
    fireEvent.change(screen.getByLabelText("Note (optional)"), { target: { value: fields.note } });
  }
}

async function rowFor(text: string): Promise<HTMLElement> {
  return (await screen.findByText(text)).closest("tr")!;
}

beforeEach(() => {
  // jsdom doesn't implement scrolling; ScrollRestoration calls it.
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("LedgerPage", () => {
  it("names the account's program in the h1", async () => {
    mockApi();

    renderAt("/accounts/1");

    expect(await screen.findByRole("heading", { level: 1, name: "Chase Ultimate Rewards" })).toBeTruthy();
  });

  it("shows the account's current points", async () => {
    mockApi({ accounts: [createAccount({ points: 84200, currency_name: "points" })] });

    renderAt("/accounts/1");

    expect((await screen.findByText("84,200")).textContent).toBe("84,200points");
  });

  it("requests the first page of the account's events", async () => {
    const fetchMock = mockApi();

    renderAt("/accounts/1");

    await vi.waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/v1/accounts/1/events?limit=25", expect.anything())
    );
  });

  it("shows an event's date in local time, kind, signed points and note", async () => {
    mockApi({ pages: onePage(createEvent({ kind: "burn", points: -12500, note: "Award flight" })) });

    renderAt("/accounts/1");

    const row = await rowFor("Award flight");
    expect(within(row).getByRole("rowheader").textContent).toBe("Dec 1, 2026, 12:30 PM");
    expect(within(row).getByText("Burn")).toBeTruthy();
    expect(within(row).getByText("−12,500")).toBeTruthy();
  });

  it("keeps the server's newest-first order", async () => {
    mockApi({
      pages: onePage(createEvent({ id: 2, note: "Newer" }), createEvent({ id: 1, note: "Older" })),
    });

    renderAt("/accounts/1");

    await screen.findByText("Newer");
    const notes = screen.getAllByRole("row").slice(1).map((r) => (r as HTMLTableRowElement).cells[3].textContent);
    expect(notes).toEqual(["Newer", "Older"]);
  });

  it("labels transfer legs as transfers", async () => {
    mockApi({ pages: onePage(createEvent({ kind: "transfer_out", points: -20000, note: "To Hyatt" })) });

    renderAt("/accounts/1");

    expect(within(await rowFor("To Hyatt")).getByText("Transfer out")).toBeTruthy();
  });

  it("says which loaded event a reversal undoes", async () => {
    mockApi({
      pages: onePage(
        createEvent({ id: 2, kind: "reversal", points: -5000, reverses_event_id: 1, note: "Fix" }),
        createEvent({ id: 1, note: "Typo" })
      ),
    });

    renderAt("/accounts/1");

    const row = await rowFor("Fix");
    expect(within(row).getByText("Undoes the earn of +5,000 on Dec 1, 2026, 12:30 PM")).toBeTruthy();
  });

  it("names the event a reversal undoes by id when it isn't loaded", async () => {
    mockApi({
      pages: onePage(createEvent({ id: 2, kind: "reversal", points: -5000, reverses_event_id: 99, note: "Fix" })),
    });

    renderAt("/accounts/1");

    expect(within(await rowFor("Fix")).getByText("Undoes event 99")).toBeTruthy();
  });

  it("marks an event undone, with no Undo button, when its reversal is loaded", async () => {
    mockApi({
      pages: onePage(
        createEvent({ id: 2, kind: "reversal", points: -5000, reverses_event_id: 1, note: "Fix" }),
        createEvent({ id: 1, note: "Typo" })
      ),
    });

    renderAt("/accounts/1");

    const row = await rowFor("Typo");
    expect(within(row).getByText("Undone")).toBeTruthy();
    expect(within(row).queryByRole("button")).toBeNull();
  });

  it("offers no Undo button on a reversal", async () => {
    mockApi({
      pages: onePage(createEvent({ id: 2, kind: "reversal", points: -5000, reverses_event_id: 99, note: "Fix" })),
    });

    renderAt("/accounts/1");

    expect(within(await rowFor("Fix")).queryByRole("button")).toBeNull();
  });

  it("names each Undo button after its event", async () => {
    mockApi();

    renderAt("/accounts/1");

    expect(
      await screen.findByRole("button", { name: "Undo earn of +5,000 on Dec 1, 2026, 12:30 PM" })
    ).toBeTruthy();
  });

  it("loads the next page with next_cursor when Load more is clicked", async () => {
    const fetchMock = mockApi({
      pages: {
        "": { events: [createEvent({ id: 2, note: "First page" })], next_cursor: "abc" },
        abc: { events: [createEvent({ id: 1, note: "Second page" })], next_cursor: null },
      },
    });
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: "Load more events" }));

    expect(await screen.findByText("Second page")).toBeTruthy();
    expect(screen.getByText("First page")).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/accounts/1/events?limit=25&cursor=abc", expect.anything());
  });

  it("moves focus to the first newly loaded row after Load more", async () => {
    mockApi({
      pages: {
        "": { events: [createEvent({ id: 2, note: "First page" })], next_cursor: "abc" },
        abc: { events: [createEvent({ id: 1, note: "Second page" })], next_cursor: null },
      },
    });
    renderAt("/accounts/1");
    const button = await screen.findByRole("button", { name: "Load more events" });
    button.focus();

    fireEvent.click(button);

    const row = await rowFor("Second page");
    await vi.waitFor(() => expect(document.activeElement).toBe(row));
  });

  it("keeps focus on Load more when the next page fails to load", async () => {
    mockApi({
      pages: { "": { events: [createEvent({ id: 2, note: "First page" })], next_cursor: "missing" } },
    });
    renderAt("/accounts/1");
    const button = await screen.findByRole("button", { name: "Load more events" });
    button.focus();

    fireEvent.click(button);

    expect(await screen.findByText(/Couldn't load more events/)).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Load more events" }));
  });

  it("hides Load more on the last page", async () => {
    mockApi();

    renderAt("/accounts/1");

    await screen.findByRole("table");
    expect(screen.queryByRole("button", { name: "Load more events" })).toBeNull();
  });

  it("says when the account has no events", async () => {
    mockApi({ pages: onePage() });

    renderAt("/accounts/1");

    expect(await screen.findByText("No events yet.")).toBeTruthy();
  });

  it("shows an error with a retry button when the events fail to load", async () => {
    mockApi({ eventsStatus: 500 });

    renderAt("/accounts/1");

    expect(await screen.findByText("Couldn't load the events.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("shows not found for an id the API doesn't know", async () => {
    mockApi({ eventsStatus: 404 });

    renderAt("/accounts/999");

    expect(await screen.findByRole("heading", { level: 1, name: "Account not found" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Back to the dashboard" }).getAttribute("href")).toBe("/");
  });

  it("shows not found for a non-numeric id without asking the API for its events", async () => {
    const fetchMock = mockApi();

    renderAt("/accounts/abc");

    expect(screen.getByRole("heading", { level: 1, name: "Account not found" })).toBeTruthy();
    await vi.waitFor(() => expect(getCallsTo(fetchMock, "/api/v1/balances")).toHaveLength(1));
    expect(getCallsTo(fetchMock, "/api/v1/accounts")).toHaveLength(0);
  });

  it("titles the document after the program", async () => {
    mockApi();

    renderAt("/accounts/1");

    await screen.findByRole("heading", { level: 1, name: "Chase Ultimate Rewards" });
    expect(document.title).toBe("Chase Ultimate Rewards · Point Pilot");
  });

  it("opens from a dashboard card and focuses the ledger's h1", async () => {
    mockApi();
    renderAt("/");

    fireEvent.click(await screen.findByRole("link", { name: "Chase Ultimate Rewards" }));

    expect(document.activeElement).toBe(
      screen.getByRole("heading", { level: 1, name: "Chase Ultimate Rewards" })
    );
  });
});

describe("LedgerPage add-event form", () => {
  it("sends an earn as positive points with the local UTC offset", async () => {
    const fetchMock = mockApi({ post: json(createEvent(), 201) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ kind: "earn", points: "5,000", when: "2026-12-01T09:30", note: "Bonus" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await vi.waitFor(() => expect(postCalls(fetchMock)).toHaveLength(1));
    expect(postCalls(fetchMock)[0][0]).toBe("/api/v1/accounts/1/events");
    expect(postedBody(fetchMock)).toEqual({
      kind: "earn",
      points: 5000,
      occurred_at: "2026-12-01T09:30:00-05:00",
      note: "Bonus",
    });
  });

  it("sends a burn as negative points from the positive amount typed", async () => {
    const fetchMock = mockApi({ post: json(createEvent(), 201) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ kind: "burn", points: "2500", when: "2026-07-01T09:30" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await vi.waitFor(() => expect(postCalls(fetchMock)).toHaveLength(1));
    expect(postedBody(fetchMock)).toMatchObject({
      kind: "burn",
      points: -2500,
      occurred_at: "2026-07-01T09:30:00-04:00",
      note: null,
    });
  });

  it("sends an adjust with the sign typed", async () => {
    const fetchMock = mockApi({ post: json(createEvent(), 201) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ kind: "adjust", points: "-300" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await vi.waitFor(() => expect(postCalls(fetchMock)).toHaveLength(1));
    expect(postedBody(fetchMock)).toMatchObject({ kind: "adjust", points: -300 });
  });

  it("previews the signed points before sending", async () => {
    mockApi();
    renderAt("/accounts/1");
    await screen.findByRole("table");

    fillForm({ kind: "expire", points: "750" });

    expect(screen.getByText(/Recorded as −750 points\./)).toBeTruthy();
  });

  it("explains a signed amount for burn instead of sending it", async () => {
    const fetchMock = mockApi();
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ kind: "burn", points: "-2500" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    expect(screen.getByText("Enter a whole number greater than 0, without a sign.")).toBeTruthy();
    expect(screen.getByLabelText(/^Points/).getAttribute("aria-invalid")).toBe("true");
    expect(postCalls(fetchMock)).toHaveLength(0);
  });

  it("moves focus to the points field when its value is invalid", async () => {
    mockApi();
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ kind: "burn", points: "-2500" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await vi.waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText(/^Points/)));
  });

  it("moves focus to the date field when only the date is missing", async () => {
    mockApi();
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });
    fireEvent.change(screen.getByLabelText("Date and time"), { target: { value: "" } });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await vi.waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText("Date and time")));
  });

  it("shows the API's validation messages next to the form", async () => {
    mockApi({
      post: json(
        { detail: [{ loc: ["body", "occurred_at"], msg: "Value error, occurred_at must not be more than a day in the future." }] },
        422
      ),
    });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Couldn't add the event.");
    expect(alert.textContent).toContain(
      "occurred_at: Value error, occurred_at must not be more than a day in the future."
    );
  });

  it("shows the API's string detail for a rejected event", async () => {
    mockApi({ post: json({ detail: "occurred_at is before the account was opened." }, 422) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    expect((await screen.findByRole("alert")).textContent).toContain(
      "occurred_at is before the account was opened."
    );
  });

  it("refetches the events and balances after adding an event", async () => {
    const fetchMock = mockApi({ post: json(createEvent(), 201) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    expect(await screen.findByText("Event added.")).toBeTruthy();
    expect(getCallsTo(fetchMock, "/api/v1/accounts/1/events").length).toBeGreaterThanOrEqual(2);
    expect(getCallsTo(fetchMock, "/api/v1/balances").length).toBeGreaterThanOrEqual(2);
  });

  it("moves focus to the cleared points field after adding an event", async () => {
    mockApi({ post: json(createEvent(), 201) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });
    const submit = screen.getByRole("button", { name: "Add event" });
    submit.focus();

    fireEvent.click(submit);

    await screen.findByText("Event added.");
    await vi.waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText(/^Points/)));
  });

  it("keeps the submit button focusable while the event is being sent", async () => {
    const fetchMock = mockApi();
    const answer = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      init?.method === "POST" ? new Promise<Response>(() => {}) : answer(url, init)
    );
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });
    const submit = screen.getByRole("button", { name: "Add event" });
    submit.focus();

    fireEvent.click(submit);

    const sending = await screen.findByRole("button", { name: "Adding…" });
    expect(sending.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(sending);
  });

  it("invalidates other accounts' cached events after adding an event", async () => {
    mockApi({ post: json(createEvent(), 201) });
    const { client } = renderAt("/accounts/1");
    await screen.findByRole("table");
    client.setQueryData(["events", 4], { pages: [], pageParams: [] });
    fillForm({ points: "100" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await screen.findByText("Event added.");
    expect(client.getQueryState(["events", 4])?.isInvalidated).toBe(true);
  });

  it("clears the points and note after adding an event", async () => {
    mockApi({ post: json(createEvent(), 201) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100", note: "Bonus" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await screen.findByText("Event added.");
    expect((screen.getByLabelText(/^Points/) as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("Note (optional)") as HTMLInputElement).value).toBe("");
  });

  it("says a held event was held for review, naming the snapshot, instead of added", async () => {
    mockApi({ post: json(createHeldItem(), 202) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    const notice = await screen.findByText(/^Held for review/);
    expect(notice.closest("[role=status]")?.textContent).toBe(
      "Held for review: dated on or before the latest snapshot (84,200 points as of Dec 10, 2026, 12:00 PM). " +
        "It isn't in the ledger yet. Resolve it in the review queue"
    );
    expect(screen.queryByText("Event added.")).toBeNull();
  });

  it("links a held event's notice to the review queue", async () => {
    mockApi({ post: json(createHeldItem(), 202) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    const link = await screen.findByRole("link", { name: "Resolve it in the review queue" });
    expect(link.getAttribute("href")).toBe("/review");
  });

  it("invalidates the review items after an event is held", async () => {
    mockApi({ post: json(createHeldItem(), 202) });
    const { client } = renderAt("/accounts/1");
    await screen.findByRole("table");
    client.setQueryData(["review-items", "list", "all"], { pages: [], pageParams: [] });
    fillForm({ points: "100" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await screen.findByText(/^Held for review/);
    expect(client.getQueryState(["review-items", "list", "all"])?.isInvalidated).toBe(true);
  });

  it("replaces a held notice with the usual confirmation on the next add", async () => {
    const fetchMock = mockApi({ post: json(createHeldItem(), 202) });
    renderAt("/accounts/1");
    await screen.findByRole("table");
    fillForm({ points: "100" });
    fireEvent.click(screen.getByRole("button", { name: "Add event" }));
    await screen.findByText(/^Held for review/);
    const answer = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      init?.method === "POST" ? json(createEvent(), 201) : answer(url, init)
    );
    fillForm({ points: "200" });

    fireEvent.click(screen.getByRole("button", { name: "Add event" }));

    await screen.findByText("Event added.");
    expect(screen.queryByText(/^Held for review/)).toBeNull();
  });
});

describe("LedgerPage undo", () => {
  it("does nothing when the confirmation is cancelled", async () => {
    const fetchMock = mockApi();
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    expect(window.confirm).toHaveBeenCalledOnce();
    expect(postCalls(fetchMock)).toHaveLength(0);
  });

  it("posts a reversal for the event once confirmed", async () => {
    const fetchMock = mockApi({ post: json({ reversals: [createEvent({ id: 2, kind: "reversal" })] }, 201) });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    expect(await screen.findByText("Undone. A reversal was added.")).toBeTruthy();
    expect(postCalls(fetchMock)[0][0]).toBe("/api/v1/accounts/1/events/1/reversal");
  });

  it("asks before undoing, naming the event", async () => {
    mockApi();
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    expect(window.confirm).toHaveBeenCalledWith(
      "Undo this earn of +5,000 on Dec 1, 2026, 12:30 PM? A reversal is added; the original stays in the ledger."
    );
  });

  it("warns that undoing a transfer leg reverses both legs", async () => {
    mockApi({ pages: onePage(createEvent({ kind: "transfer_out", points: -20000 })) });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    expect(vi.mocked(window.confirm).mock.calls[0][0]).toMatch(/Both legs are reversed, on both accounts/);
  });

  it("warns that undoing an event from a review decision reverses everything it wrote and re-opens the item", async () => {
    mockApi({
      pages: onePage(createEvent({ kind: "adjust", points: -1200, review_item_id: 7, review_resolution_id: 10 })),
    });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    expect(vi.mocked(window.confirm).mock.calls[0][0]).toBe(
      "Undo this review decision? Every event it wrote is reversed, on every account it touched, " +
        "not just this one. The originals stay in the ledger, and the review item goes back to the " +
        "review queue to be decided again."
    );
  });

  it("treats a transfer leg written by a review decision as part of that decision", async () => {
    mockApi({
      pages: onePage(createEvent({ kind: "transfer_out", points: -20000, review_item_id: 7, review_resolution_id: 10 })),
    });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    expect(vi.mocked(window.confirm).mock.calls[0][0]).toMatch(/^Undo this review decision\?/);
  });

  it("says a review item is back in the queue after undoing its decision, with a link to it", async () => {
    mockApi({
      pages: onePage(createEvent({ kind: "adjust", points: -1200, review_item_id: 7, review_resolution_id: 10 })),
      post: json({ reversals: [createEvent({ id: 2, kind: "reversal", points: 1200 })] }, 201),
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    const status = await screen.findByText(/^Undone\. A reversal was added\./);
    expect(status.textContent).toBe(
      "Undone. A reversal was added. The review item is back in the queue to be decided again. " +
        "Decide it again in the review queue"
    );
    expect(within(status).getByRole("link").getAttribute("href")).toBe("/review");
  });

  it("does not mention the review queue after undoing an ordinary event", async () => {
    mockApi({ post: json({ reversals: [createEvent({ id: 2, kind: "reversal" })] }, 201) });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    const status = await screen.findByText(/^Undone\./);
    expect(status.textContent).toBe("Undone. A reversal was added.");
  });

  it("refetches the pending review items after an undo, so a re-opened item and the nav count show", async () => {
    const fetchMock = mockApi({
      pages: onePage(createEvent({ kind: "adjust", points: -1200, review_item_id: 7, review_resolution_id: 10 })),
      post: json({ reversals: [createEvent({ id: 2, kind: "reversal", points: 1200 })] }, 201),
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { client } = renderAt("/accounts/1");
    const undo = await screen.findByRole("button", { name: /^Undo/ });
    await vi.waitFor(() =>
      expect(client.getQueryState(["review-items", "list", "pending"])?.status).toBe("success")
    );
    client.setQueryData(["review-items", "list", "resolved"], { pages: [], pageParams: [] });
    const before = getCallsTo(fetchMock, "/api/v1/review-items?status=pending").length;

    fireEvent.click(undo);

    await screen.findByText(/^Undone\./);
    await vi.waitFor(() =>
      expect(getCallsTo(fetchMock, "/api/v1/review-items?status=pending").length).toBeGreaterThan(before)
    );
    expect(client.getQueryState(["review-items", "list", "resolved"])?.isInvalidated).toBe(true);
  });

  it("refetches the events and balances after an undo", async () => {
    const fetchMock = mockApi({ post: json({ reversals: [createEvent({ id: 2, kind: "reversal" })] }, 201) });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    await screen.findByText("Undone. A reversal was added.");
    expect(getCallsTo(fetchMock, "/api/v1/accounts/1/events").length).toBeGreaterThanOrEqual(2);
    expect(getCallsTo(fetchMock, "/api/v1/balances").length).toBeGreaterThanOrEqual(2);
  });

  it("invalidates the other account's events after an undo, as a transfer has a leg there", async () => {
    mockApi({ post: json({ reversals: [createEvent({ id: 2, kind: "reversal" })] }, 201) });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { client } = renderAt("/accounts/1");
    await screen.findByRole("table");
    client.setQueryData(["events", 4], { pages: [], pageParams: [] });

    fireEvent.click(screen.getByRole("button", { name: /^Undo/ }));

    await screen.findByText("Undone. A reversal was added.");
    expect(client.getQueryState(["events", 4])?.isInvalidated).toBe(true);
  });

  it("says the event was already undone on a 409", async () => {
    mockApi({ post: json({ detail: "Event 1 has already been reversed." }, 409) });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    expect((await screen.findByRole("alert")).textContent).toBe(
      "This event was already undone, perhaps in another tab. The list has been refreshed."
    );
  });

  it("shows the API's reason on a 422", async () => {
    mockApi({ post: json({ detail: "Event 1 is a reversal; undoing a reversal is not supported." }, 422) });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    expect((await screen.findByRole("alert")).textContent).toBe(
      "Couldn't undo the event. Event 1 is a reversal; undoing a reversal is not supported."
    );
  });

  it("moves focus to the outcome, since the pressed button may be gone", async () => {
    mockApi({ post: json({ detail: "Already reversed." }, 409) });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/accounts/1");

    fireEvent.click(await screen.findByRole("button", { name: /^Undo/ }));

    const alert = await screen.findByRole("alert");
    await vi.waitFor(() => expect(document.activeElement).toBe(alert));
  });
});
