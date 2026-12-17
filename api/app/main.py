"""FastAPI entrypoint. Run from api/ with the venv active: dev (or uvicorn app.main:app --reload)"""

from fastapi import APIRouter, FastAPI

from app.routes import (
    accounts,
    balance_snapshots,
    balances,
    ledger_events,
    programs,
    review_items,
    transfer_ratios,
    transfers,
)

# Everything, /health and the docs included, lives under one prefix and nothing stays at the
# root. One dev-proxy rule then covers every API path, SPA pages such as /programs can never
# collide with an API path, and production can serve the web build and the API from one origin
# without CORS. The version lets a breaking change ship as /api/v2 alongside v1.
API_PREFIX = "/api/v1"

app = FastAPI(
    title="Point Pilot API",
    docs_url=f"{API_PREFIX}/docs",
    redoc_url=f"{API_PREFIX}/redoc",
    openapi_url=f"{API_PREFIX}/openapi.json",
    # Defaults to /docs/oauth2-redirect, which would leave a route at the root.
    swagger_ui_oauth2_redirect_url=f"{API_PREFIX}/docs/oauth2-redirect",
)

api = APIRouter(prefix=API_PREFIX)
api.include_router(programs.router)
api.include_router(accounts.router)
api.include_router(ledger_events.router)
api.include_router(balance_snapshots.router)
api.include_router(transfers.router)
api.include_router(transfer_ratios.router)
api.include_router(balances.router)
api.include_router(review_items.router)


@api.get("/health")
def health() -> dict[str, str]:
    """Smoke check: the server is up. Does not touch the database."""
    return {"status": "ok"}


# Included last, after every route is on `api`, so the result never depends on how include_router works.
app.include_router(api)
