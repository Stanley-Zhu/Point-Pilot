/* Shared by every resource module in src/api/, so they all reach the API the same way. */

/*
 * By default requests go same-origin under /api, which the Vite dev proxy strips before
 * forwarding to the API (see vite.config.ts). The prefix keeps API paths apart from SPA
 * routes such as /programs. VITE_API_URL points straight at an API root instead, unprefixed,
 * but another origin needs CORS on the API, which isn't set up yet; until then the browser
 * blocks the request and the page shows its error state.
 */
export const API_BASE: string = import.meta.env.VITE_API_URL ?? "/api";
export const USE_SAMPLE: boolean = import.meta.env.VITE_USE_SAMPLE === "true";

/** GET an API path such as "/programs" and parse the JSON body; throws on a non-2xx status. */
export async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { Accept: "application/json" },
  });
  if (!res.ok) throw new Error(`Request failed (${res.status}) for ${path}`);
  return (await res.json()) as T;
}
