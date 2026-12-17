import { afterEach, describe, expect, it, vi } from "vitest";
import { createEvent, type LedgerEventCreate } from "./ledgerEvents";
import { fetchReviewItemsPage, resolveReviewItem } from "./reviewItems";
import { sampleReviewItem } from "./sampleReviewItems";

const EVENT: LedgerEventCreate = {
  kind: "earn",
  points: 1200,
  occurred_at: "2026-11-01T00:00:00Z",
  note: null,
};

function stubFetch(body: unknown, status: number) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("writes that may be held for review", () => {
  it("reports a 201 as recorded, with what was written", async () => {
    const event = { id: 7, kind: "earn", points: 1200 };
    stubFetch(event, 201);

    const outcome = await createEvent(3, EVENT);

    expect(outcome).toEqual({ outcome: "recorded", recorded: event });
  });

  it("reports a 202 as held, with the review item", async () => {
    const item = sampleReviewItem(5);
    stubFetch(item, 202);

    const outcome = await createEvent(3, EVENT);

    expect(outcome).toEqual({ outcome: "held", review_item: item });
  });
});

describe("review item requests", () => {
  it("asks for one status a page at a time", async () => {
    const fetchMock = stubFetch({ review_items: [], next_cursor: null }, 200);

    await fetchReviewItemsPage("pending", "abc");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/review-items?status=pending&limit=25&cursor=abc",
      expect.anything()
    );
  });

  it("posts the action to the item's resolution", async () => {
    const fetchMock = stubFetch(sampleReviewItem(1), 201);

    await resolveReviewItem(6, "adjust");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/review-items/6/resolution",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ action: "adjust" }) })
    );
  });
});
