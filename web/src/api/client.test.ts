import { describe, expect, it } from "vitest";
import { apiUrl } from "./client";

describe("apiUrl", () => {
  it("puts the path under /pointpilot on the same origin by default", () => {
    expect(apiUrl("/programs", undefined)).toBe("/pointpilot/programs");
  });

  it("treats an empty VITE_API_URL as unset", () => {
    expect(apiUrl("/programs", "")).toBe("/pointpilot/programs");
  });

  it("puts the /pointpilot prefix after a VITE_API_URL origin", () => {
    expect(apiUrl("/programs", "http://127.0.0.1:8000")).toBe(
      "http://127.0.0.1:8000/pointpilot/programs"
    );
  });
});
