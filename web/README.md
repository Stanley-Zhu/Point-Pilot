# Point Pilot web

React 19 + Vite + TypeScript + TanStack Query frontend for Point Pilot. It shows the dashboard
(one card per account, from `GET /balances`).

## Run it

From `web/`:

```powershell
npm install
npm run dev       # http://localhost:5173
```

Start the API first (root README, step 2) unless you use sample mode.

| Script | What it does |
| --- | --- |
| `npm run dev` | Dev server with HMR and the `/api` proxy |
| `npm run build` | Type-check (`tsc -b`) and build to `dist/` |
| `npm run preview` | Serve the built `dist/`, with the same `/api` proxy |
| `npm run lint` | ESLint |

## The `/api` proxy

The app calls the API under `/api` (for example `/api/balances`). The dev and preview servers
proxy `/api/*` to `http://127.0.0.1:8000` and strip the prefix, so the API sees `/balances`.
The prefix keeps API paths apart from app routes of the same name, such as `/programs` or
`/ledger`. See `vite.config.ts`.

Outside the dev and preview servers, serve the API from the same origin as the app, behind a
reverse proxy that forwards `/api/*` to the API and strips the prefix. The API has no CORS
middleware, so a browser blocks responses from an API on a different origin. If a separate
origin is ever needed, adding `CORSMiddleware` to the API is a follow-up.

## Environment variables

Copy `.env.example` to `.env.local` (gitignored) to set them. They are typed in
`src/vite-env.d.ts`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `VITE_API_URL` | `/api` | API base URL; empty also means `/api`. Keep it a same-origin path (for example `/points-api`), since the API has no CORS. |
| `VITE_USE_SAMPLE` | unset | `true` renders built-in sample data with no API running. |

## Sample mode

`VITE_USE_SAMPLE=true` makes the query hooks return the data in `src/api/sample.ts` instead of
calling the API. It is in the real API shape, so the pages behave as they would against a
live backend. The dashboard footer says "Sample data." while it is on.

## Layout

```
src/api/types.ts     Types mirroring the Pydantic schemas in api/app/schemas/ (snake_case)
src/api/client.ts    fetch wrapper; throws ApiError with the status and FastAPI's detail
src/api/queries.ts   TanStack Query hooks and the shared queryKeys
src/api/sample.ts    Sample data for VITE_USE_SAMPLE
src/pages/           One component per page
src/styles/          Page styles; color tokens live in src/index.css
```

When an API schema changes, update `src/api/types.ts` to match.
