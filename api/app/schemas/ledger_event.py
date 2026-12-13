"""Ledger event request and response shapes."""

import uuid
from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ledger import MAX_POINTS, latest_occurred_at

# Mirrors ck_ledger_events_kind.
LedgerEventKind = Literal[
    "earn", "burn", "transfer_in", "transfer_out", "expire", "adjust", "reversal"
]

# Mirrors ck_ledger_events_kind, minus transfers (two linked events) and reversals (their own route).
ManualEventKind = Literal["earn", "burn", "expire", "adjust"]

# Mirrors ck_ledger_events_source.
LedgerEventSource = Literal["manual", "csv", "email", "reconciliation"]

# Also the floor for opened_on, which the route checks later. Kept here so far years Postgres
# stores but psycopg can't read back (such as year 1 BC or 10000 UTC) never reach the database.
EARLIEST_OCCURRED_AT = datetime(1970, 1, 1, tzinfo=UTC)


class LedgerEventCreate(BaseModel):
    # No source or external_ref: an event recorded through the API is always 'manual'.
    kind: ManualEventKind
    points: int = Field(ge=-MAX_POINTS, le=MAX_POINTS)
    # Aware only: a naive time would silently take the database session's time zone.
    occurred_at: AwareDatetime
    note: str | None = None

    @field_validator("occurred_at")
    @classmethod
    def occurred_at_in_range(cls, value: datetime) -> datetime:
        # Compared as aware datetimes, not converted: astimezone(UTC) overflows near year 1 or 9999.
        if value < EARLIEST_OCCURRED_AT:
            raise ValueError("occurred_at must not be before 1970-01-01T00:00:00Z.")
        if value > latest_occurred_at():
            raise ValueError("occurred_at must not be more than a day in the future.")
        return value

    @model_validator(mode="after")
    def sign_matches_kind(self) -> Self:
        # Mirrors ck_ledger_events_sign_matches_kind, so the client gets a clear 422, not a 500.
        if self.kind == "earn" and self.points <= 0:
            raise ValueError("points must be positive for an earn event.")
        if self.kind in ("burn", "expire") and self.points >= 0:
            raise ValueError(f"points must be negative for a {self.kind} event.")
        if self.kind == "adjust" and self.points == 0:
            raise ValueError("points must not be 0 for an adjust event.")
        return self


class LedgerEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    kind: LedgerEventKind
    points: int
    occurred_at: datetime
    recorded_at: datetime
    source: LedgerEventSource
    external_ref: str | None
    note: str | None
    transfer_group_id: uuid.UUID | None
    reverses_event_id: int | None
    snapshot_id: int | None


class LedgerEventPage(BaseModel):
    """GET /api/v1/accounts/{account_id}/events response: one page, newest first."""

    events: list[LedgerEventRead]
    # Pass back as ?cursor= for the next page; null on the last page.
    next_cursor: str | None


class ReversalsRead(BaseModel):
    """POST .../reversal response: one reversal per event in the undone operation."""

    # A list even for a single event, so a transfer's two reversals fit the same shape.
    reversals: list[LedgerEventRead]
