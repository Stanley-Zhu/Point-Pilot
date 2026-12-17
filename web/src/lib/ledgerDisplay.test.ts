import { describe, expect, it } from "vitest";
import type { LedgerEventRead } from "../api/ledgerEvents";
import {
  formatOccurredAt,
  formatSignedPoints,
  localInputToIso,
  parseAccountId,
  signedPoints,
  toLocalInputValue,
  undoneEventIds,
} from "./ledgerDisplay";

function createEvent(overrides: Partial<LedgerEventRead> = {}): LedgerEventRead {
  return {
    id: 1,
    account_id: 1,
    kind: "earn",
    points: 1000,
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

describe("signedPoints", () => {
  it("keeps an earn positive", () => {
    expect(signedPoints("earn", "5000")).toBe(5000);
  });

  it("makes a burn negative from the positive amount typed", () => {
    expect(signedPoints("burn", "5000")).toBe(-5000);
  });

  it("makes an expire negative from the positive amount typed", () => {
    expect(signedPoints("expire", "250")).toBe(-250);
  });

  it("rejects a signed amount for a kind that supplies its own sign", () => {
    expect(signedPoints("burn", "-5000")).toBeNull();
  });

  it("rejects zero for earn", () => {
    expect(signedPoints("earn", "0")).toBeNull();
  });

  it("keeps the sign typed for an adjust", () => {
    expect(signedPoints("adjust", "-300")).toBe(-300);
  });

  it("rejects zero for an adjust", () => {
    expect(signedPoints("adjust", "0")).toBeNull();
  });

  it("accepts thousands separators", () => {
    expect(signedPoints("earn", "12,500")).toBe(12500);
  });

  it("rejects a fraction", () => {
    expect(signedPoints("earn", "10.5")).toBeNull();
  });

  it("rejects a number too large to send exactly", () => {
    expect(signedPoints("earn", "99999999999999999999")).toBeNull();
  });
});

describe("localInputToIso", () => {
  it("adds the standard-time offset in winter", () => {
    expect(localInputToIso("2026-12-01T09:30")).toBe("2026-12-01T09:30:00-05:00");
  });

  it("adds the daylight-time offset in summer", () => {
    expect(localInputToIso("2026-07-01T09:30")).toBe("2026-07-01T09:30:00-04:00");
  });

  it("returns null for an empty value", () => {
    expect(localInputToIso("")).toBeNull();
  });

  it("round-trips a local date through the input format", () => {
    const value = toLocalInputValue(new Date(2026, 11, 1, 9, 5));

    expect(value).toBe("2026-12-01T09:05");
  });
});

describe("formatting", () => {
  it("prefixes a gain with a plus", () => {
    expect(formatSignedPoints(5000)).toBe("+5,000");
  });

  it("prefixes a loss with a minus sign", () => {
    expect(formatSignedPoints(-5000)).toBe("−5,000");
  });

  it("shows an event's time in the local time zone", () => {
    expect(formatOccurredAt("2026-12-01T17:30:00Z")).toBe("Dec 1, 2026, 12:30 PM");
  });
});

describe("undoneEventIds", () => {
  it("collects the ids that loaded reversals undo", () => {
    const events = [createEvent({ id: 2, kind: "reversal", reverses_event_id: 1 }), createEvent({ id: 1 })];

    expect([...undoneEventIds(events)]).toEqual([1]);
  });
});

describe("parseAccountId", () => {
  it("reads a positive whole number", () => {
    expect(parseAccountId("42")).toBe(42);
  });

  it.each(["abc", "0", "-1", "1.5", "007", "99999999999999999999"])("rejects %s", (param) => {
    expect(parseAccountId(param)).toBeNull();
  });
});
