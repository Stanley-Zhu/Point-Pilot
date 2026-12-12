import type { ProgramRead } from "./programs";

/*
 * Sample GET /pointpilot/programs response for VITE_USE_SAMPLE=true, in the API's real shape and order
 * (by name). sampleBalances builds its accounts from these, so the two screens agree.
 */
const SAMPLE_PROGRAMS: readonly ProgramRead[] = [
  {
    id: 1,
    name: "Chase Ultimate Rewards",
    kind: "bank",
    currency_name: "points",
    expiry_rule: null,
  },
  {
    id: 5,
    name: "Delta SkyMiles",
    kind: "airline",
    currency_name: "miles",
    expiry_rule: null,
  },
  {
    id: 2,
    name: "Marriott Bonvoy",
    kind: "hotel",
    currency_name: "points",
    expiry_rule: "24 months of inactivity",
  },
  {
    id: 3,
    name: "United MileagePlus",
    kind: "airline",
    currency_name: "miles",
    expiry_rule: "18 months of inactivity",
  },
  {
    id: 4,
    name: "World of Hyatt",
    kind: "hotel",
    currency_name: "points",
    expiry_rule: null,
  },
];

export function samplePrograms(): ProgramRead[] {
  return SAMPLE_PROGRAMS.map((p) => ({ ...p }));
}

export function sampleProgram(id: number): ProgramRead {
  const program = SAMPLE_PROGRAMS.find((p) => p.id === id);
  if (!program) throw new Error(`No sample program with id ${id}`);
  return { ...program };
}
