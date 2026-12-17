import { describe, expect, it } from "vitest";
import { sampleBalances } from "./sampleBalances";
import { sampleEvents, sampleEventsPage } from "./sampleEvents";
import { samplePrograms } from "./samplePrograms";
import { REVIEW_ACTIONS_BY_KIND } from "./reviewItems";
import { sampleBalanceAt, sampleReviewItem, sampleReviewItemsPage } from "./sampleReviewItems";

describe("sample data", () => {
  it("lists sample programs by name, as GET /api/v1/programs does", () => {
    const names = samplePrograms().map((p) => p.name);

    expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)));
  });

  it("gives every sample balance the fields of its sample program", () => {
    const programs = new Map(samplePrograms().map((p) => [p.id, p]));

    const { accounts } = sampleBalances();

    for (const a of accounts) {
      const program = programs.get(a.program_id);
      expect(program).toBeDefined();
      expect([a.program_name, a.program_kind, a.currency_name, a.expiry_rule]).toEqual([
        program!.name,
        program!.kind,
        program!.currency_name,
        program!.expiry_rule,
      ]);
    }
  });

  it("sums each sample account's events to its sample balance, as the API does", () => {
    const { accounts } = sampleBalances();

    for (const a of accounts) {
      const sum = sampleEvents(a.account_id).reduce((total, e) => total + e.points, 0);
      expect([a.account_id, sum]).toEqual([a.account_id, a.points]);
    }
  });

  it("pages the sample events with a cursor until next_cursor is null", () => {
    const first = sampleEventsPage(1, null, 25);

    const second = sampleEventsPage(1, first.next_cursor, 25);

    expect(first.events).toHaveLength(25);
    expect(second.next_cursor).toBeNull();
    expect([...first.events, ...second.events]).toEqual(sampleEvents(1));
  });

  it("reports an unknown sample account as not found", () => {
    expect(() => sampleEventsPage(99, null, 25)).toThrow(/404/);
  });

  it("has pending sample review items of every kind, each offering its kind's actions", () => {
    const pending = sampleReviewItemsPage("pending", null, 25).review_items;

    expect(new Set(pending.map((i) => i.kind))).toEqual(new Set(["snapshot", "event", "transfer"]));
    for (const item of pending) {
      expect([item.id, item.allowed_actions]).toEqual([item.id, REVIEW_ACTIONS_BY_KIND[item.kind]]);
      expect(item.resolution).toBeNull();
    }
  });

  it("filters the sample review items by status, as GET /api/v1/review-items does", () => {
    const all = sampleReviewItemsPage("all", null, 25).review_items;

    const byStatus = (["pending", "resolved", "dismissed"] as const).flatMap(
      (status) => sampleReviewItemsPage(status, null, 25).review_items
    );

    const ascending = (ids: number[]) => [...ids].sort((a, b) => a - b);
    expect(ascending(byStatus.map((i) => i.id))).toEqual(ascending(all.map((i) => i.id)));
    expect(all.map((i) => i.id)).toEqual([...all.map((i) => i.id)].sort((a, b) => b - a));
  });

  it("names each sample review item's accounts as the sample balances do", () => {
    const balances = new Map(sampleBalances().accounts.map((a) => [a.account_id, a]));

    for (const item of sampleReviewItemsPage("all", null, 25).review_items) {
      for (const a of item.accounts) {
        expect(a.program_name).toBe(balances.get(a.account_id)?.program_name);
      }
    }
  });

  it("previews each pending sample snapshot's gap against the sample ledger", () => {
    const pending = sampleReviewItemsPage("pending", null, 25).review_items;

    for (const item of pending) {
      if (item.kind !== "snapshot") continue;
      const accountId = item.accounts[0].account_id;
      const ledger = sampleBalanceAt(accountId, item.request.balance_as_of);
      expect(item.preview).toMatchObject({ ledger_points: ledger, gap: item.request.points - ledger });
    }
  });

  it("holds each sample conflict's snapshot at the sample ledger's balance on its date", () => {
    for (const item of sampleReviewItemsPage("all", null, 25).review_items) {
      for (const c of item.conflicts) {
        expect([c.snapshot_id, sampleBalanceAt(c.account_id, c.balance_as_of)]).toEqual([
          c.snapshot_id,
          c.points,
        ]);
      }
    }
  });

  it("has a re-opened sample review item whose undone resolution's events are all in the sample ledger, reversed", () => {
    const reopened = sampleReviewItemsPage("pending", null, 25).review_items.filter(
      (i) => i.previous_resolutions.length > 0
    );

    expect(reopened).toHaveLength(1);
    const [previous] = reopened[0].previous_resolutions;
    const ledger = sampleEvents(reopened[0].accounts[0].account_id);
    const reversed = new Set(ledger.map((e) => e.reverses_event_id));
    expect(previous.events.length).toBeGreaterThan(0);
    for (const e of previous.events) {
      expect([e.id, e.review_item_id, reversed.has(e.id)]).toEqual([e.id, reopened[0].id, true]);
    }
  });

  it("reports an unknown sample review item as not found", () => {
    expect(() => sampleReviewItem(99)).toThrow(/404/);
  });
});
