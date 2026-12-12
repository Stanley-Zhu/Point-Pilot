/* Thin fetch wrapper for the Point Pilot API. */

// Defaults to /api so the dev server (and any reverse proxy) can route API calls by prefix,
// keeping them apart from SPA paths such as /ledger. `||` so an empty VITE_API_URL falls back
// too. See vite.config.ts.
const BASE_URL = (import.meta.env.VITE_API_URL || "/api").replace(/\/+$/, "");

/** One entry of FastAPI's 422 validation `detail` list. */
export interface ValidationIssue {
  loc: (string | number)[];
  msg: string;
  type: string;
}

/** FastAPI sends a string for HTTPException and a list for request validation errors. */
export type ErrorDetail = string | ValidationIssue[];

export class ApiError extends Error {
  readonly status: number;
  readonly detail: ErrorDetail | null;

  constructor(status: number, detail: ErrorDetail | null, path: string) {
    super(ApiError.describe(status, detail, path));
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }

  private static describe(status: number, detail: ErrorDetail | null, path: string): string {
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      return detail.map((issue) => issue.msg).join("; ");
    }
    return `Request failed (${status}) for ${path}`;
  }
}

function isValidationIssue(item: unknown): item is ValidationIssue {
  return (
    typeof item === "object" &&
    item !== null &&
    typeof (item as { msg?: unknown }).msg === "string"
  );
}

async function readDetail(res: Response): Promise<ErrorDetail | null> {
  // Error bodies are not guaranteed to be FastAPI JSON (a proxy can answer with HTML or
  // nothing), so a body that doesn't parse, or a detail of any other shape, means "no detail"
  // and the message falls back to "Request failed (status)".
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object" && "detail" in body) {
      const detail: unknown = (body as { detail: unknown }).detail;
      if (typeof detail === "string") return detail;
      if (Array.isArray(detail) && detail.length > 0 && detail.every(isValidationIssue)) {
        return detail;
      }
    }
  } catch {
    // Fall through.
  }
  return null;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";

  const res = await fetch(`${BASE_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (!res.ok) throw new ApiError(res.status, await readDetail(res), path);
  // DELETE answers 204 with an empty body, which res.json() would reject.
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body: unknown) => request<T>("POST", path, body),
  delete: (path: string) => request<void>("DELETE", path),
};
