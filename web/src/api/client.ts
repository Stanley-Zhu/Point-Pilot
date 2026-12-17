/* Shared by every resource module in src/api/, so they all reach the API the same way. */

/*
 * The API serves everything under /api/v1 (see api/app/main.py). By default requests go
 * same-origin, and the Vite dev proxy forwards /api/... to the API unchanged (see
 * vite.config.ts). VITE_API_URL is just the API's origin, such as http://127.0.0.1:8000, with
 * the prefix still added here; but another origin needs CORS on the API, which isn't set up
 * yet, so until then the browser blocks the request and the page shows its error state.
 */
const API_PREFIX = "/api/v1";

export const USE_SAMPLE: boolean = import.meta.env.VITE_USE_SAMPLE === "true";

/**
 * The full URL for an API path such as "/programs". `||`, not `??`, so an empty VITE_API_URL=
 * (easy to leave in a .env file) counts as unset and the request stays same-origin. Trailing
 * slashes are dropped so an origin copied as http://127.0.0.1:8000/ doesn't produce //api/v1.
 */
export function apiUrl(path: string, origin: string | undefined = import.meta.env.VITE_API_URL): string {
  return `${(origin || "").replace(/\/+$/, "")}${API_PREFIX}${path}`;
}

/** The API's interactive docs, served by the API itself, not by the web app. */
export const API_DOCS_URL: string = apiUrl("/docs");

/** A non-2xx response. `messages` holds the API's `detail`, so a page can show why. */
export class ApiError extends Error {
  readonly status: number;
  readonly messages: string[];

  constructor(status: number, path: string, messages: string[] = []) {
    super(`Request failed (${status}) for ${path}`);
    this.name = "ApiError";
    this.status = status;
    this.messages = messages;
  }
}

interface ValidationIssue {
  loc?: unknown[];
  msg?: unknown;
}

/**
 * FastAPI's `detail` is a string for an HTTPException, or a list of issues for a request that
 * fails validation. Each issue names its field (without the "body" prefix) so it reads on its own.
 */
export function detailMessages(detail: unknown): string[] {
  if (typeof detail === "string") return [detail];
  if (!Array.isArray(detail)) return [];
  return detail.map((issue: ValidationIssue) => {
    const msg = String(issue?.msg ?? "Invalid value.");
    const field = (issue?.loc ?? []).filter((part) => part !== "body").join(".");
    return field ? `${field}: ${msg}` : msg;
  });
}

async function readError(res: Response, path: string): Promise<ApiError> {
  let messages: string[] = [];
  try {
    messages = detailMessages(((await res.json()) as { detail?: unknown })?.detail);
  } catch {
    // Not JSON, such as a proxy's error page; the status alone has to do.
  }
  return new ApiError(res.status, path, messages);
}

/** GET an API path such as "/programs" and parse the JSON body; throws ApiError on a non-2xx status. */
export async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(apiUrl(path), {
    headers: { Accept: "application/json" },
  });
  if (!res.ok) throw await readError(res, path);
  return (await res.json()) as T;
}

/** A parsed 2xx response with its status, for writes where 201 and 202 mean different things. */
export interface StatusAndBody<T> {
  status: number;
  body: T;
}

/**
 * POST a JSON body (or none) to an API path and return the status with the parsed body; throws
 * ApiError on a non-2xx status. For endpoints that answer 201 when they write and 202 when they
 * hold the request for review (see reviewItems.ts).
 */
export async function postJsonWithStatus<T>(path: string, body?: unknown): Promise<StatusAndBody<T>> {
  const res = await fetch(apiUrl(path), {
    method: "POST",
    headers: {
      Accept: "application/json",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw await readError(res, path);
  return { status: res.status, body: (await res.json()) as T };
}

/** POST a JSON body (or none) to an API path; throws ApiError on a non-2xx status. */
export async function postJson<T>(path: string, body?: unknown): Promise<T> {
  return (await postJsonWithStatus<T>(path, body)).body;
}
