import { describe, expect, it } from "vitest";
import { sampleBalances } from "./sampleBalances";
import { samplePrograms } from "./samplePrograms";

describe("sample data", () => {
  it("lists sample programs by name, as GET /pointpilot/programs does", () => {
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
});
