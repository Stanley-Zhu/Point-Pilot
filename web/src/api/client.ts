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

/** GET an API path such as "/programs" and parse the JSON body; throws on a non-2xx status. */
export async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(apiUrl(path), {
    headers: { Accept: "application/json" },
  });
  if (!res.ok) throw new Error(`Request failed (${res.status}) for ${path}`);
  return (await res.json()) as T;
}
