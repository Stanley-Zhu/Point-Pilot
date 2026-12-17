// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LedgerEventRead } from "../api/ledgerEvents";
import type {
  EventReviewItem,
  ReviewAccount,
  ReviewItemPage,
  ReviewItemRead,
  ReviewResolution,
  ReviewStatusFilter,
  SnapshotReviewItem,
  TransferReviewItem,
} from "../api/reviewItems";
import { routes } from "../routes";

let renderCount = 0;

// The real route table, so the ?status= filter, the nav count and the layout's focus are real.
function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  renderCount += 1;
  const [pathname, search = ""] = path.split("?");
  const router = createMemoryRouter(routes, {
    initialEntries: [{ pathname, search: search && `?${search}`, key: `review-${renderCount}` }],
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
  return { client, router };
}

// Times in December, so they read in New York standard time (the tests' pinned zone).
const HELD_AT = "2026-12-01T17:00:00Z"; // Dec 1, 2026, 12:00 PM
const SNAPSHOT_AT = "2026-12-10T17:00:00Z"; // Dec 10, 2026, 12:00 PM
const CREATED_AT = "2026-12-14T17:00:00Z";

function createAccount(overrides: Partial<ReviewAccount> = {}): ReviewAccount {
  return {
    account_id: 3,
    program_id: 3,
    program_name: "Marriott Bonvoy",
    currency_name: "points",
    ...overrides,
  };
}

const CHASE = createAccount({ account_id: 1, program_id: 1, program_name: "Chase Ultimate Rewards" });
const UNITED = createAccount({
  account_id: 4,
  program_id: 4,
  program_name: "United MileagePlus",
  currency_name: "miles",
});

function createSnapshotItem(overrides: Partial<SnapshotReviewItem> = {}): SnapshotReviewItem {
  return {
    id: 6,
    kind: "snapshot",
    status: "pending",
    created_at: CREATED_AT,
    accounts: [createAccount()],
    conflicts: [{ account_id: 3, snapshot_id: 103, points: 42650, balance_as_of: SNAPSHOT_AT }],
    allowed_actions: ["adjust", "history", "dismiss"],
    resolution: null,
    previous_resolutions: [],
    request: { points: 25400, balance_as_of: HELD_AT, source: "manual", external_ref: null },
    preview: { ledger_points: 24000, gap: 1400, next_snapshot_id: 103, next_balance_as_of: SNAPSHOT_AT },
    ...overrides,
  };
}

function createEventItem(overrides: Partial<EventReviewItem> = {}): EventReviewItem {
  return {
    id: 5,
    kind: "event",
    status: "pending",
    created_at: CREATED_AT,
    accounts: [createAccount()],
    conflicts: [{ account_id: 3, snapshot_id: 103, points: 42650, balance_as_of: SNAPSHOT_AT }],
    allowed_actions: ["missing", "already_counted", "dismiss"],
    resolution: null,
    previous_resolutions: [],
    request: { kind: "earn", points: 1200, occurred_at: HELD_AT, source: "manual", note: "Dining bonus" },
    preview: {
      offsets: [{ account_id: 3, points: -1200, occurred_at: SNAPSHOT_AT, snapshot_id: 103 }],
    },
    ...overrides,
  };
}

function createTransferItem(overrides: Partial<TransferReviewItem> = {}): TransferReviewItem {
  return {
    id: 4,
    kind: "transfer",
    status: "pending",
    created_at: CREATED_AT,
    accounts: [CHASE, UNITED],
    conflicts: [{ account_id: 1, snapshot_id: 101, points: 84200, balance_as_of: SNAPSHOT_AT }],
    allowed_actions: ["missing", "already_counted", "dismiss"],
    resolution: null,
    previous_resolutions: [],
    request: {
      from_account_id: 1,
      to_account_id: 4,
      points_out: 10000,
      points_in: 10000,
      occurred_at: HELD_AT,
      source: "manual",
      note: null,
      bonus_percent: 0,
    },
    preview: {
      offsets: [{ account_id: 1, points: 10000, occurred_at: SNAPSHOT_AT, snapshot_id: 101 }],
    },
    ...overrides,
  };
}

function createLedgerEvent(overrides: Partial<LedgerEventRead> = {}): LedgerEventRead {
  return {
    id: 90,
    account_id: 3,
    kind: "adjust",
    points: 1400,
    occurred_at: HELD_AT,
    recorded_at: CREATED_AT,
    source: "reconciliation",
    external_ref: null,
    note: null,
    transfer_group_id: null,
    reverses_event_id: null,
    snapshot_id: 200,
    review_item_id: 6,
    review_resolution_id: 1,
    ...overrides,
  };
}

/** An earlier decision whose events were all undone, as previous_resolutions lists it. */
function createUndoneResolution(overrides: Partial<ReviewResolution> = {}): ReviewResolution {
  return {
    id: 10,
    action: "missing",
    resolved_at: "2026-12-14T20:00:00Z", // Dec 14, 2026, 3:00 PM
    snapshot_id: null,
    events: [createLedgerEvent({ kind: "earn", points: 1200, source: "manual", snapshot_id: null, review_item_id: 5, review_resolution_id: 10 })],
    events_reversed: true,
    ...overrides,
  };
}

/** A snapshot item whose first decision (adjust) stored snapshot 200 and was then undone. */
function createReopenedSnapshotItem(): SnapshotReviewItem {
  return createSnapshotItem({
    allowed_actions: ["adjust", "history"],
    previous_resolutions: [
      createUndoneResolution({
        action: "adjust",
        snapshot_id: 200,
        events: [createLedgerEvent(), createLedgerEvent({ id: 91, points: -1400, occurred_at: SNAPSHOT_AT })],
      }),
    ],
  });
}

/** The item as the resolution endpoint returns it once decided. */
function resolved(item: ReviewItemRead, overrides: Partial<NonNullable<ReviewItemRead["resolution"]>> = {}) {
  const action = overrides.action ?? item.allowed_actions[0];
  return {
    ...item,
    status: action === "dismiss" ? "dismissed" : "resolved",
    allowed_actions: [],
    preview: null,
    resolution: {
      id: 1,
      action,
      resolved_at: "2026-12-15T17:00:00Z",
      snapshot_id: null,
      events: [],
      events_reversed: false,
      ...overrides,
    },
  } as ReviewItemRead;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

function onePage(...items: ReviewItemRead[]): ReviewItemPage {
  return { review_items: items, next_cursor: null };
}

interface FakeApi {
  /** Pages per status filter, keyed by the cursor that requests them ("" for the first page). */
  lists?: Partial<Record<ReviewStatusFilter, Record<string, ReviewItemPage>>>;
  listStatus?: number;
  /** The response to any POST. */
  post?: Response;
}

/** A fetch stub answering like the API, so a test only states what differs. */
function mockApi(api: FakeApi = {}) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") return api.post?.clone() ?? json({}, 201);
    if (url.startsWith("/api/v1/review-items")) {
      if (api.listStatus) return json({ detail: "boom" }, api.listStatus);
      const params = new URL(url, "http://test").searchParams;
      const status = (params.get("status") ?? "pending") as ReviewStatusFilter;
      const pages = api.lists?.[status] ?? { "": onePage() };
      return json(pages[params.get("cursor") ?? ""]);
    }
    if (url === "/api/v1/balances") return json({ accounts: [] });
    return json({ detail: "Not Found" }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function pending(...items: ReviewItemRead[]): FakeApi["lists"] {
  return { pending: { "": onePage(...items) } };
}

function postCalls(fetchMock: ReturnType<typeof mockApi>) {
  return fetchMock.mock.calls.filter(([, init]) => init?.method === "POST");
}

function listCalls(fetchMock: ReturnType<typeof mockApi>, status: ReviewStatusFilter) {
  return fetchMock.mock.calls.filter(([url]) => url.startsWith(`/api/v1/review-items?status=${status}`));
}

async function cardFor(title: string): Promise<HTMLElement> {
  return screen.findByRole("article", { name: title });
}

/** A card's facts as "term: description" lines, the way a screen reader pairs them. */
function facts(card: HTMLElement): string[] {
  const terms = within(card).getAllByRole("term");
  return terms.map((t) => `${t.textContent}: ${t.nextElementSibling?.textContent}`);
}

function actionButton(card: HTMLElement, label: string): HTMLElement {
  return within(card).getByRole("button", { name: new RegExp(`^${label}`) });
}

/** Each choice's label and the consequence it is described by. */
function choices(card: HTMLElement): string[] {
  return within(card)
    .getAllByRole("button")
    .map((b) => {
      const label = b.firstChild?.textContent ?? "";
      const hint = document.getElementById(b.getAttribute("aria-describedby") ?? "")?.textContent;
      return `${label}: ${hint}`;
    });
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

describe("ReviewPage", () => {
  it("has the h1 Review queue", async () => {
    mockApi();

    renderAt("/review");

    expect(await screen.findByRole("heading", { level: 1, name: "Review queue" })).toBeTruthy();
  });

  it("titles the document", () => {
    mockApi();

    renderAt("/review");

    expect(document.title).toBe("Review queue · Point Pilot");
  });

  it("requests the pending items by default", async () => {
    const fetchMock = mockApi();

    renderAt("/review");

    await vi.waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/v1/review-items?status=pending&limit=25", expect.anything())
    );
  });

  it("says when nothing is waiting for review", async () => {
    mockApi();

    renderAt("/review");

    expect(await screen.findByText("Nothing to review.")).toBeTruthy();
  });

  it("shows an error with a retry button when the items fail to load", async () => {
    mockApi({ listStatus: 500 });

    renderAt("/review");

    expect(await screen.findByText("Couldn't load the review items.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });
});

describe("ReviewPage item explanations", () => {
  it("explains an older snapshot: what was held, why, and the ledger's balance then", async () => {
    mockApi({ lists: pending(createSnapshotItem()) });

    renderAt("/review");

    expect(facts(await cardFor("Older balance for Marriott Bonvoy"))).toEqual([
      "Held entry: Marriott Bonvoy reported 25,400 points as of Dec 1, 2026, 12:00 PM.",
      "Why it was held: It's older than Marriott Bonvoy's latest snapshot, 42,650 points as of Dec 10, 2026, 12:00 PM.",
      "Before you choose: The ledger shows 24,000 points on that date, a gap of +1,400 points.",
    ]);
  });

  it("says when an older snapshot agrees with the ledger at its date", async () => {
    mockApi({
      lists: pending(
        createSnapshotItem({
          preview: { ledger_points: 25400, gap: 0, next_snapshot_id: 103, next_balance_as_of: SNAPSHOT_AT },
        })
      ),
    });

    renderAt("/review");

    const card = await cardFor("Older balance for Marriott Bonvoy");
    expect(facts(card)[2]).toBe(
      "Before you choose: The ledger shows the same 25,400 points on that date, so including it corrects nothing."
    );
  });

  it("offers an older snapshot's three choices, each with its consequence", async () => {
    mockApi({ lists: pending(createSnapshotItem()) });

    renderAt("/review");

    expect(choices(await cardFor("Older balance for Marriott Bonvoy"))).toEqual([
      "Include and correct history: Balance history from Dec 1, 2026, 12:00 PM to Dec 10, 2026, 12:00 PM is corrected by +1,400 points; the current balance is unchanged.",
      "Log as history: Saved as a record only; no balance changes.",
      "Discard: Nothing is saved, and this can't be undone.",
    ]);
  });

  it("explains a backdated event and the offset Already counted would write", async () => {
    mockApi({ lists: pending(createEventItem()) });

    renderAt("/review");

    expect(facts(await cardFor("Backdated earn on Marriott Bonvoy"))).toEqual([
      "Held entry: Earn of +1,200 points on Dec 1, 2026, 12:00 PM, noted “Dining bonus”.",
      "Why it was held: It's dated on or before the latest snapshot on Marriott Bonvoy (42,650 points as of Dec 10, 2026, 12:00 PM), which may already count it.",
      "Before you choose: “Already counted” would also write an adjust of −1,200 points on Marriott Bonvoy, dated Dec 10, 2026, 12:00 PM, at the snapshot that counted it.",
    ]);
  });

  it("offers a backdated event's three choices, each with its consequence", async () => {
    mockApi({ lists: pending(createEventItem()) });

    renderAt("/review");

    expect(choices(await cardFor("Backdated earn on Marriott Bonvoy"))).toEqual([
      "Missing from balance — add it: The balance changes by +1,200 points.",
      "Already counted: Recorded in history with an offset; the current balance is unchanged.",
      "Discard: Nothing is saved, and this can't be undone.",
    ]);
  });

  it("explains a backdated transfer from one program to the other", async () => {
    mockApi({ lists: pending(createTransferItem()) });

    renderAt("/review");

    const card = await cardFor("Backdated transfer from Chase Ultimate Rewards to United MileagePlus");
    expect(facts(card)).toEqual([
      "Held entry: 10,000 points from Chase Ultimate Rewards became 10,000 miles at United MileagePlus on Dec 1, 2026, 12:00 PM.",
      "Why it was held: It's dated on or before the latest snapshot on Chase Ultimate Rewards (84,200 points as of Dec 10, 2026, 12:00 PM), which may already count it.",
      "Before you choose: “Already counted” would also write an adjust of +10,000 points on Chase Ultimate Rewards, dated Dec 10, 2026, 12:00 PM, at the snapshot that counted it.",
    ]);
  });

  it("says which transfer balances change for each choice when only one side has a snapshot", async () => {
    mockApi({ lists: pending(createTransferItem()) });

    renderAt("/review");

    const card = await cardFor("Backdated transfer from Chase Ultimate Rewards to United MileagePlus");
    expect(choices(card).slice(0, 2)).toEqual([
      "Missing from balance — add it: Chase Ultimate Rewards changes by −10,000 points and United MileagePlus changes by +10,000 miles.",
      "Already counted: Recorded in history with an offset; United MileagePlus changes by +10,000 miles.",
    ]);
  });

  it("names the transfer bonus in the held entry", async () => {
    const item = createTransferItem();
    mockApi({
      lists: pending({ ...item, request: { ...item.request, points_in: 13000, bonus_percent: 30 } }),
    });

    renderAt("/review");

    const card = await cardFor("Backdated transfer from Chase Ultimate Rewards to United MileagePlus");
    expect(facts(card)[0]).toMatch(/became 13,000 miles at United MileagePlus on .*, with a 30% bonus\.$/);
  });
});

describe("ReviewPage resolving", () => {
  it("posts the chosen action to the item's resolution", async () => {
    const item = createSnapshotItem();
    const fetchMock = mockApi({ lists: pending(item), post: json(resolved(item, { action: "history" }), 201) });
    renderAt("/review");
    const card = await cardFor("Older balance for Marriott Bonvoy");

    fireEvent.click(actionButton(card, "Log as history"));

    await vi.waitFor(() => expect(postCalls(fetchMock)).toHaveLength(1));
    const [url, init] = postCalls(fetchMock)[0];
    expect(url).toBe("/api/v1/review-items/6/resolution");
    expect(JSON.parse(String(init?.body))).toEqual({ action: "history" });
  });

  it("confirms what was done, with the events written", async () => {
    const item = createSnapshotItem();
    mockApi({
      lists: pending(item),
      post: json(
        resolved(item, {
          action: "adjust",
          events: [createLedgerEvent(), createLedgerEvent({ id: 91, points: -1400 })],
        }),
        201
      ),
    });
    renderAt("/review");

    fireEvent.click(actionButton(await cardFor("Older balance for Marriott Bonvoy"), "Include and correct history"));

    const message = await screen.findByText(
      "Older balance for Marriott Bonvoy: included, and balance history corrected. 2 ledger events were written."
    );
    expect(message.getAttribute("role")).toBe("status");
  });

  it("moves focus to the confirmation, since the resolved card leaves the list", async () => {
    const item = createEventItem();
    mockApi({ lists: pending(item), post: json(resolved(item, { action: "missing" }), 201) });
    renderAt("/review");

    fireEvent.click(actionButton(await cardFor("Backdated earn on Marriott Bonvoy"), "Missing from balance"));

    await screen.findByText(/added as missing from the balance/);
    expect(document.activeElement).toBe(screen.getByRole("status"));
  });

  it("refetches the review items after resolving", async () => {
    const item = createEventItem();
    const fetchMock = mockApi({ lists: pending(item), post: json(resolved(item, { action: "missing" }), 201) });
    renderAt("/review");
    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    const before = listCalls(fetchMock, "pending").length;

    fireEvent.click(actionButton(card, "Missing from balance"));

    await screen.findByText(/added as missing from the balance/);
    expect(listCalls(fetchMock, "pending").length).toBeGreaterThan(before);
  });

  it("invalidates balances, events and snapshots after resolving", async () => {
    const item = createTransferItem();
    mockApi({ lists: pending(item), post: json(resolved(item, { action: "missing" }), 201) });
    const { client } = renderAt("/review");
    const card = await cardFor("Backdated transfer from Chase Ultimate Rewards to United MileagePlus");
    client.setQueryData(["balances"], { accounts: [] });
    client.setQueryData(["events", 4], { pages: [], pageParams: [] });
    client.setQueryData(["snapshots", 1], { snapshots: [], next_cursor: null });

    fireEvent.click(actionButton(card, "Missing from balance"));

    await screen.findByText(/added as missing from the balance/);
    expect(client.getQueryState(["balances"])?.isInvalidated).toBe(true);
    expect(client.getQueryState(["events", 4])?.isInvalidated).toBe(true);
    expect(client.getQueryState(["snapshots", 1])?.isInvalidated).toBe(true);
  });

  it("keeps the pressed button focusable while the resolution is being sent", async () => {
    const fetchMock = mockApi({ lists: pending(createEventItem()) });
    const answer = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      init?.method === "POST" ? new Promise<Response>(() => {}) : answer(url, init)
    );
    renderAt("/review");
    const button = actionButton(await cardFor("Backdated earn on Marriott Bonvoy"), "Already counted");
    button.focus();

    fireEvent.click(button);

    const sending = await screen.findByRole("button", { name: /^Saving…/ });
    expect(sending).toBe(button);
    expect(sending.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(sending);
  });

  it("asks before discarding, saying it can't be undone", async () => {
    mockApi({ lists: pending(createEventItem()) });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/review");

    fireEvent.click(actionButton(await cardFor("Backdated earn on Marriott Bonvoy"), "Discard"));

    expect(window.confirm).toHaveBeenCalledWith(
      "Discard the backdated earn on Marriott Bonvoy? Nothing is saved, and this can't be undone."
    );
  });

  it("does not discard when the confirmation is cancelled", async () => {
    const fetchMock = mockApi({ lists: pending(createEventItem()) });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/review");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");

    fireEvent.click(actionButton(card, "Discard"));

    // The POST would only go out after a tick; the buttons would already show it had started.
    expect(actionButton(card, "Discard").getAttribute("aria-disabled")).toBe("false");
    expect(postCalls(fetchMock)).toHaveLength(0);
  });

  it("posts dismiss once the discard is confirmed", async () => {
    const item = createEventItem();
    const fetchMock = mockApi({ lists: pending(item), post: json(resolved(item, { action: "dismiss" }), 201) });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/review");

    fireEvent.click(actionButton(await cardFor("Backdated earn on Marriott Bonvoy"), "Discard"));

    await vi.waitFor(() => expect(postCalls(fetchMock)).toHaveLength(1));
    expect(JSON.parse(String(postCalls(fetchMock)[0][1]?.body))).toEqual({ action: "dismiss" });
  });

  it("does not ask before the other actions", async () => {
    const item = createEventItem();
    mockApi({ lists: pending(item), post: json(resolved(item, { action: "already_counted" }), 201) });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/review");

    fireEvent.click(actionButton(await cardFor("Backdated earn on Marriott Bonvoy"), "Already counted"));

    await screen.findByText(/recorded as already counted/);
    expect(window.confirm).not.toHaveBeenCalled();
  });

  it("says on the card when the item was already resolved, with a way to refresh", async () => {
    const fetchMock = mockApi({
      lists: pending(createEventItem()),
      post: json({}, 409),
    });
    renderAt("/review");
    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    // As the API would now: resolved elsewhere, so no longer pending. The card must stay anyway.
    const answer = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith("/api/v1/review-items") && init?.method !== "POST" ? json(onePage()) : answer(url, init)
    );

    fireEvent.click(actionButton(card, "Missing from balance"));

    const alert = await within(card).findByRole("alert");
    expect(alert.textContent).toMatch(/^This item was already resolved or discarded, perhaps in another tab\./);
    expect(within(alert).getByRole("button", { name: "Refresh the list" })).toBeTruthy();
  });

  it("shows the API's message on a 409, naming the events to undo before deciding again", async () => {
    const detail =
      "Review item 5 has already been resolved. To decide it again, first undo event 90 on account 3 " +
      "(undoing one undoes every event of the resolution).";
    mockApi({ lists: pending(createEventItem()), post: json({ detail }, 409) });
    renderAt("/review");
    const card = await cardFor("Backdated earn on Marriott Bonvoy");

    fireEvent.click(actionButton(card, "Missing from balance"));

    const alert = await within(card).findByRole("alert");
    expect(alert.textContent).toBe(`${detail} Refresh to see what was decided.Refresh the list`);
  });

  it("refetches the list when Refresh is pressed after a 409", async () => {
    const fetchMock = mockApi({
      lists: pending(createEventItem()),
      post: json({ detail: "Already resolved." }, 409),
    });
    renderAt("/review");
    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    fireEvent.click(actionButton(card, "Missing from balance"));
    const refresh = await within(card).findByRole("button", { name: "Refresh the list" });
    const before = listCalls(fetchMock, "pending").length;

    fireEvent.click(refresh);

    await screen.findByText("The list has been refreshed.");
    expect(listCalls(fetchMock, "pending").length).toBeGreaterThan(before);
  });

  it("shows the API's reason on the card on a 422, and keeps the item pending", async () => {
    mockApi({
      lists: pending(createTransferItem()),
      post: json({ detail: "Balance 4,000 does not cover points_out 10,000." }, 422),
    });
    renderAt("/review");
    const title = "Backdated transfer from Chase Ultimate Rewards to United MileagePlus";

    fireEvent.click(actionButton(await cardFor(title), "Missing from balance"));

    const alert = await within(await cardFor(title)).findByRole("alert");
    expect(alert.textContent).toBe(
      "Couldn't resolve it. Balance 4,000 does not cover points_out 10,000. It's still pending."
    );
    expect(actionButton(await cardFor(title), "Missing from balance")).toBeTruthy();
  });

  it("refetches the item after a 422, as its preview may have changed", async () => {
    const fetchMock = mockApi({
      lists: pending(createTransferItem()),
      post: json({ detail: "Balance too low." }, 422),
    });
    renderAt("/review");
    const card = await cardFor("Backdated transfer from Chase Ultimate Rewards to United MileagePlus");
    const before = listCalls(fetchMock, "pending").length;

    fireEvent.click(actionButton(card, "Missing from balance"));

    await within(card).findByRole("alert");
    await vi.waitFor(() => expect(listCalls(fetchMock, "pending").length).toBeGreaterThan(before));
  });
});

describe("ReviewPage decided items", () => {
  it("shows what was decided, when, and the events written", async () => {
    const item = resolved(createSnapshotItem(), {
      action: "adjust",
      snapshot_id: 200,
      events: [createLedgerEvent(), createLedgerEvent({ id: 91, points: -1400, occurred_at: SNAPSHOT_AT })],
    });
    mockApi({ lists: { resolved: { "": onePage(item) } } });

    renderAt("/review?status=resolved");

    const decision = within(await cardFor("Older balance for Marriott Bonvoy")).getByRole("region", {
      name: "Decision",
    });
    expect(decision.textContent).toBe(
      "Decision" +
        "Included, and balance history corrected on Dec 15, 2026, 12:00 PM." +
        "The snapshot was saved. Ledger events written:" +
        "Adjust of +1,400 points on Marriott Bonvoy, dated Dec 1, 2026, 12:00 PM" +
        "Adjust of −1,400 points on Marriott Bonvoy, dated Dec 10, 2026, 12:00 PM"
    );
  });

  it("links each written event to its account's ledger", async () => {
    const item = resolved(createEventItem(), { action: "missing", events: [createLedgerEvent({ points: 1200 })] });
    mockApi({ lists: { resolved: { "": onePage(item) } } });

    renderAt("/review?status=resolved");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    expect(within(card).getByRole("link", { name: /^Adjust of \+1,200/ }).getAttribute("href")).toBe("/accounts/3");
  });

  it("shows a re-decided item's undone earlier decision before the decision in force", async () => {
    const item = resolved(createEventItem({ previous_resolutions: [createUndoneResolution()] }), {
      id: 11,
      action: "already_counted",
    });
    mockApi({ lists: { resolved: { "": onePage(item) } } });

    renderAt("/review?status=resolved");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    expect(within(card).getAllByRole("region").map((r) => r.querySelector("h3")?.textContent)).toEqual([
      "Previous decisions",
      "Decision",
    ]);
    expect(within(card).getByRole("region", { name: "Previous decisions" }).textContent).toMatch(
      /^Previous decisionsUndone Added as missing from the balance on Dec 14, 2026, 3:00 PM\./
    );
  });

  it("does not mark a re-decided item as back in the queue, or say it stays resolved", async () => {
    const item = resolved(createEventItem({ previous_resolutions: [createUndoneResolution()] }), {
      id: 11,
      action: "already_counted",
    });
    mockApi({ lists: { resolved: { "": onePage(item) } } });

    renderAt("/review?status=resolved");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    expect(within(card).queryByText("Back in the queue")).toBeNull();
    expect(card.textContent).not.toMatch(/stays resolved/);
  });

  it("says a re-decided snapshot item kept the snapshot its earlier decision saved", async () => {
    const item = resolved(createReopenedSnapshotItem(), { id: 11, action: "history", snapshot_id: 200 });
    mockApi({ lists: { resolved: { "": onePage(item) } } });

    renderAt("/review?status=resolved");

    const decision = within(await cardFor("Older balance for Marriott Bonvoy")).getByRole("region", {
      name: "Decision",
    });
    expect(within(decision).getByText("The snapshot saved by the earlier decision was kept. No ledger events were written.")).toBeTruthy();
  });

  it("shows a dismissed item as discarded, with nothing saved and no choices", async () => {
    const item = resolved(createEventItem(), { action: "dismiss" });
    mockApi({ lists: { dismissed: { "": onePage(item) } } });

    renderAt("/review?status=dismissed");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    expect(within(card).getByText("Dismissed")).toBeTruthy();
    expect(within(card).getByText("Nothing was saved.")).toBeTruthy();
    expect(within(card).queryAllByRole("button")).toHaveLength(0);
  });

  it("leaves out the preview once an item is decided", async () => {
    mockApi({ lists: { resolved: { "": onePage(resolved(createSnapshotItem(), { action: "history" })) } } });

    renderAt("/review?status=resolved");

    const card = await cardFor("Older balance for Marriott Bonvoy");
    expect(within(card).getAllByRole("term").map((t) => t.textContent)).toEqual(["Held entry", "Why it was held"]);
  });
});

describe("ReviewPage re-opened items", () => {
  it("marks a pending item whose decision was undone as back in the queue", async () => {
    mockApi({ lists: pending(createEventItem({ previous_resolutions: [createUndoneResolution()] })) });

    renderAt("/review");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    expect(within(card).getByText(/^The last decision was undone/).textContent).toBe(
      "Back in the queue The last decision was undone, so it's waiting for a decision again."
    );
  });

  it("does not mark an item decided for the first time as back in the queue", async () => {
    mockApi({ lists: pending(createEventItem()) });

    renderAt("/review");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    expect(within(card).queryByText("Back in the queue")).toBeNull();
    expect(within(card).queryByRole("region", { name: "Previous decisions" })).toBeNull();
  });

  it("lists the earlier decision: what was chosen, when, and the events it wrote, now undone", async () => {
    mockApi({ lists: pending(createEventItem({ previous_resolutions: [createUndoneResolution()] })) });

    renderAt("/review");

    const previous = within(await cardFor("Backdated earn on Marriott Bonvoy")).getByRole("region", {
      name: "Previous decisions",
    });
    expect(previous.textContent).toBe(
      "Previous decisions" +
        "Undone Added as missing from the balance on Dec 14, 2026, 3:00 PM. It wrote 1 ledger event, since undone:" +
        "Earn of +1,200 points on Marriott Bonvoy, dated Dec 1, 2026, 12:00 PM"
    );
  });

  it("lists every earlier decision, oldest first", async () => {
    mockApi({
      lists: pending(
        createEventItem({
          previous_resolutions: [
            createUndoneResolution(),
            createUndoneResolution({ id: 11, action: "already_counted", resolved_at: "2026-12-15T20:00:00Z" }),
          ],
        })
      ),
    });

    renderAt("/review");

    const previous = within(await cardFor("Backdated earn on Marriott Bonvoy")).getByRole("region", {
      name: "Previous decisions",
    });
    expect(within(previous).getAllByText(/^Undone$/)).toHaveLength(2);
    expect(previous.textContent).toMatch(/Added as missing from the balance on Dec 14.*Recorded as already counted on Dec 15/);
  });

  it("links an earlier decision's events to their account's ledger", async () => {
    mockApi({ lists: pending(createEventItem({ previous_resolutions: [createUndoneResolution()] })) });

    renderAt("/review");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    expect(within(card).getByRole("link", { name: /^Earn of \+1,200/ }).getAttribute("href")).toBe("/accounts/3");
  });

  it("still offers the choices on a re-opened item", async () => {
    mockApi({ lists: pending(createEventItem({ previous_resolutions: [createUndoneResolution()] })) });

    renderAt("/review");

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    expect(choices(card).map((c) => c.split(":")[0])).toEqual([
      "Missing from balance — add it",
      "Already counted",
      "Discard",
    ]);
  });

  it("says a re-opened snapshot item's snapshot is already saved, leaving correcting or logging it", async () => {
    mockApi({ lists: pending(createReopenedSnapshotItem()) });

    renderAt("/review");

    const card = await cardFor("Older balance for Marriott Bonvoy");
    expect(
      within(card).getByText(
        "The snapshot is already saved from the earlier decision, so it can't be discarded. What's left is whether to correct balance history with it or keep it as a record."
      )
    ).toBeTruthy();
  });

  it("offers a re-opened snapshot item only its allowed actions, described against the saved snapshot", async () => {
    mockApi({ lists: pending(createReopenedSnapshotItem()) });

    renderAt("/review");

    expect(choices(await cardFor("Older balance for Marriott Bonvoy"))).toEqual([
      "Include and correct history: Balance history from Dec 1, 2026, 12:00 PM to Dec 10, 2026, 12:00 PM is corrected by +1,400 points; the current balance is unchanged.",
      "Log as history: The saved snapshot stays as a record only; no balance changes.",
    ]);
  });

  it("does not say the snapshot is saved on a snapshot item never decided", async () => {
    mockApi({ lists: pending(createSnapshotItem()) });

    renderAt("/review");

    const card = await cardFor("Older balance for Marriott Bonvoy");
    expect(within(card).queryByText(/already saved from the earlier decision/)).toBeNull();
  });

  it("resolves a re-opened item again with the chosen action", async () => {
    const item = createEventItem({ previous_resolutions: [createUndoneResolution()] });
    const fetchMock = mockApi({
      lists: pending(item),
      post: json(resolved(item, { id: 11, action: "already_counted" }), 201),
    });
    renderAt("/review");

    fireEvent.click(actionButton(await cardFor("Backdated earn on Marriott Bonvoy"), "Already counted"));

    await screen.findByText(/recorded as already counted/);
    expect(postCalls(fetchMock)[0][0]).toBe("/api/v1/review-items/5/resolution");
    expect(JSON.parse(String(postCalls(fetchMock)[0][1]?.body))).toEqual({ action: "already_counted" });
  });
});

describe("ReviewPage status filter and paging", () => {
  it("marks Pending as the current filter by default", async () => {
    mockApi();

    renderAt("/review");

    const filter = screen.getByRole("navigation", { name: "Review status" });
    expect(within(filter).getByRole("link", { name: "Pending" }).getAttribute("aria-current")).toBe("true");
  });

  it("requests the resolved items when the Resolved filter is chosen", async () => {
    const fetchMock = mockApi();
    renderAt("/review");
    const filter = screen.getByRole("navigation", { name: "Review status" });

    fireEvent.click(within(filter).getByRole("link", { name: "Resolved" }));

    await vi.waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/v1/review-items?status=resolved&limit=25", expect.anything())
    );
    expect(within(filter).getByRole("link", { name: "Resolved" }).getAttribute("aria-current")).toBe("true");
  });

  it("reads the filter from the URL", async () => {
    const fetchMock = mockApi();

    renderAt("/review?status=all");

    await vi.waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("/api/v1/review-items?status=all&limit=25", expect.anything())
    );
  });

  it("falls back to Pending for an unknown filter in the URL", async () => {
    mockApi();

    renderAt("/review?status=bogus");

    const filter = screen.getByRole("navigation", { name: "Review status" });
    expect(within(filter).getByRole("link", { name: "Pending" }).getAttribute("aria-current")).toBe("true");
  });

  it("loads the next page with next_cursor when Load more is clicked", async () => {
    const fetchMock = mockApi({
      lists: {
        pending: {
          "": { review_items: [createSnapshotItem()], next_cursor: "c2" },
          c2: onePage(createEventItem()),
        },
      },
    });
    renderAt("/review");

    fireEvent.click(await screen.findByRole("button", { name: "Load more items" }));

    expect(await cardFor("Backdated earn on Marriott Bonvoy")).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/review-items?status=pending&limit=25&cursor=c2",
      expect.anything()
    );
  });

  it("moves focus to the first newly loaded card after Load more", async () => {
    mockApi({
      lists: {
        pending: {
          "": { review_items: [createSnapshotItem()], next_cursor: "c2" },
          c2: onePage(createEventItem()),
        },
      },
    });
    renderAt("/review");

    fireEvent.click(await screen.findByRole("button", { name: "Load more items" }));

    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    await vi.waitFor(() => expect(document.activeElement).toBe(card));
  });

  it("hides Load more on the last page", async () => {
    mockApi({ lists: pending(createSnapshotItem()) });

    renderAt("/review");

    await cardFor("Older balance for Marriott Bonvoy");
    expect(screen.queryByRole("button", { name: "Load more items" })).toBeNull();
  });
});

describe("Review nav link", () => {
  it("shows the pending count", async () => {
    mockApi({ lists: pending(createSnapshotItem(), createEventItem(), createTransferItem()) });

    renderAt("/");

    expect(await screen.findByRole("link", { name: "Review (3)" })).toBeTruthy();
  });

  it("shows no count when nothing is pending", async () => {
    mockApi();

    const { client } = renderAt("/");

    await vi.waitFor(() =>
      expect(client.getQueryState(["review-items", "list", "pending"])?.status).toBe("success")
    );
    expect(screen.getByRole("link", { name: "Review" })).toBeTruthy();
  });

  it("marks a count as partial when there are more pages", async () => {
    mockApi({ lists: { pending: { "": { review_items: [createSnapshotItem()], next_cursor: "c2" } } } });

    renderAt("/");

    expect(await screen.findByRole("link", { name: "Review (1+)" })).toBeTruthy();
  });

  it("opens the Review page and focuses its h1", async () => {
    mockApi();
    renderAt("/");

    fireEvent.click(await screen.findByRole("link", { name: "Review" }));

    expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1, name: "Review queue" }));
  });

  it("drops the resolved item from the count", async () => {
    const item = createEventItem();
    const fetchMock = mockApi({ lists: pending(item), post: json(resolved(item, { action: "missing" }), 201) });
    renderAt("/review");
    const card = await cardFor("Backdated earn on Marriott Bonvoy");
    await screen.findByRole("link", { name: "Review (1)" });
    const answer = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith("/api/v1/review-items") && init?.method !== "POST" ? json(onePage()) : answer(url, init)
    );

    fireEvent.click(actionButton(card, "Missing from balance"));

    expect(await screen.findByRole("link", { name: "Review" })).toBeTruthy();
  });
});
