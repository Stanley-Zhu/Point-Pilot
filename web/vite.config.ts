import react from '@vitejs/plugin-react'
import { defineConfig, type ProxyOptions } from 'vite'

// The API is mounted under /api and the prefix is stripped, so SPA routes such as /ledger
// or /programs never collide with API paths of the same name. The API itself has no /api prefix.
const apiProxy: Record<string, ProxyOptions> = {
  '/api/': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
    rewrite: (path) => path.replace(/^\/api/, ''),
  },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: { proxy: apiProxy },
  // `npm run preview` serves the built app, which calls the same /api paths.
  preview: { proxy: apiProxy },
})
