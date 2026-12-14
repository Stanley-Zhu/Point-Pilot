import { describe, expect, it } from "vitest";
import { sampleBalances } from "./sampleBalances";
import { sampleEvents, sampleEventsPage } from "./sampleEvents";
import { samplePrograms } from "./samplePrograms";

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
});
