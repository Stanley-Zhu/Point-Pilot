"""Ledger event request and response shapes."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.ledger import (
    EARLIEST_OCCURRED_AT,
    MAX_POINTS,
    LedgerEventKind,
    LedgerEventSource,
    latest_occurred_at,
)

# Mirrors ck_ledger_events_kind, minus transfers (two linked events) and reversals (their own route).
ManualEventKind = Literal["earn", "burn", "expire", "adjust"]



# The points cap, occurred_at range and AwareDatetime back up API input; record_event is the authority.
class LedgerEventCreate(BaseModel):
    # No source or external_ref: an event recorded through the API is always 'manual'.
    # The sign is checked by record_event, with every other ledger rule.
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
