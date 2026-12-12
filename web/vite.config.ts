/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The expiry tests are about timezone off-by-one bugs, which a UTC machine (such as CI) can't
// show. Pin a zone west of UTC with daylight saving. Set here rather than as a TZ= prefix in
// the npm script, which PowerShell doesn't support; test workers inherit it.
if (process.env.VITEST) {
  process.env.TZ = 'America/New_York'
}

// The dev server forwards API paths to the local API, so the browser stays same-origin
// and the API needs no CORS setup. Add a path here when the web app starts calling it.
const API_TARGET = 'http://127.0.0.1:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/balances': API_TARGET,
      '/health': API_TARGET,
    },
  },
  test: {
    // Pure helpers run in node; component tests opt into jsdom per file.
    environment: 'node',
  },
})
