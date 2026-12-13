import { describe, expect, it } from "vitest";
import { apiUrl } from "./client";

describe("apiUrl", () => {
  it("puts the path under /api/v1 on the same origin by default", () => {
    expect(apiUrl("/programs", undefined)).toBe("/api/v1/programs");
  });

  it("treats an empty VITE_API_URL as unset", () => {
    expect(apiUrl("/programs", "")).toBe("/api/v1/programs");
  });

  it("puts the /api/v1 prefix after a VITE_API_URL origin", () => {
    expect(apiUrl("/programs", "http://127.0.0.1:8000")).toBe(
      "http://127.0.0.1:8000/api/v1/programs"
    );
  });

  it("drops trailing slashes from a VITE_API_URL origin", () => {
    expect(apiUrl("/programs", "http://127.0.0.1:8000/")).toBe(
      "http://127.0.0.1:8000/api/v1/programs"
    );
  });
});
