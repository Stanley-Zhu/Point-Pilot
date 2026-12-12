import { useQuery } from "@tanstack/react-query";
import { USE_SAMPLE, getJson } from "./client";

/* Mirrors api/app/schemas/program.py (ProgramRead). Fields stay snake_case, as the API
 * sends them, so there is no mapping layer to drift out of sync. */

// Mirrors ProgramKind in api/app/schemas/program.py (ck_programs_kind).
export type ProgramKind = "bank" | "hotel" | "airline" | "other";

export interface ProgramRead {
  id: number;
  name: string;
  kind: ProgramKind;
  currency_name: string;
  expiry_rule: string | null;
}

/** GET /pointpilot/programs returns a bare array, already ordered by name. */
export async function fetchPrograms(): Promise<ProgramRead[]> {
  if (USE_SAMPLE) {
    // Dynamic import keeps the sample data out of the main bundle when it isn't used.
    const { samplePrograms } = await import("./samplePrograms");
    return samplePrograms();
  }

  return getJson<ProgramRead[]>("/programs");
}

export function usePrograms() {
  return useQuery({ queryKey: ["programs"], queryFn: fetchPrograms });
}
