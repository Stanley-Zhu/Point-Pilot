/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The expiry tests are about timezone off-by-one bugs, which a UTC machine (such as CI) can't
// show. Pin a zone west of UTC with daylight saving. Set here rather than as a TZ= prefix in
// the npm script, which PowerShell doesn't support; test workers inherit it.
if (process.env.VITEST) {
  process.env.TZ = 'America/New_York'
}

const API_TARGET = 'http://127.0.0.1:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      /*
       * The API serves everything under /api/v1 (see api/app/main.py), so one rule forwards
       * every API path unchanged and new endpoints need no entry here. The rule matches /api/
       * rather than /api/v1/ so a future /api/v2 served alongside v1 needs no change either.
       * The browser stays same-origin, so the API needs no CORS setup. SPA routes such as
       * /programs never start with /api/, so a refresh on them still gets index.html.
       * `vite preview` reuses this proxy.
       */
      // Trailing slash so only /api/... matches, never a page path that merely starts with the
      // same letters, such as a future /apidocs page.
      '/api/': API_TARGET,
    },
  },
  test: {
    // Pure helpers run in node; component tests opt into jsdom per file.
    environment: 'node',
    // Vitest loads web/.env* like the dev server does, so a developer's .env.local with
    // VITE_API_URL or VITE_USE_SAMPLE=true would change the URLs the fetch-mocked tests expect,
    // or skip fetch entirely. Pin them so tests always use the default same-origin API.
    env: {
      VITE_API_URL: '',
      VITE_USE_SAMPLE: 'false',
    },
  },
})
