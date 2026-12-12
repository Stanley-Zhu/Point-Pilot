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
       * The web app calls the API as /api/<path> (see src/api/client.ts); the dev server strips
       * the prefix and forwards to the API, so the browser stays same-origin and the API needs
       * no CORS setup. A prefix, rather than proxying /programs and /balances directly, because
       * SPA routes share those names: a refresh on /programs must get index.html, and a path
       * split is exact, where telling the two apart by the Accept header would be a guess.
       * It also means new endpoints need no entry here. `vite preview` reuses this proxy.
       */
      // Trailing slash so only /api/... matches, not an SPA path like /apiary.
      '/api/': {
        target: API_TARGET,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
  test: {
    // Pure helpers run in node; component tests opt into jsdom per file.
    environment: 'node',
  },
})
