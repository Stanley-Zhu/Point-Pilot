"""Ledger event request and response shapes."""

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

from app.ledger import (
    EARLIEST_OCCURRED_AT,
    MAX_POINTS,
    LedgerEventKind,
    LedgerEventSource,
    latest_occurred_at,
)

# Mirrors ck_ledger_events_kind, minus transfers and reversals, which have their own routes.
ManualEventKind = Literal["earn", "burn", "expire", "adjust"]


def ledger_time_in_range(field: str) -> Callable[[datetime], datetime]:
    """A validator for a time that dates ledger events; `field` names it in the error."""

    def check(value: datetime) -> datetime:
        # Compared as aware datetimes, not converted: astimezone(UTC) overflows near year 1 or 9999.
        if value < EARLIEST_OCCURRED_AT:
            raise ValueError(f"{field} must not be before 1970-01-01T00:00:00Z.")
        if value > latest_occurred_at():
            raise ValueError(f"{field} must not be more than a day in the future.")
        return value

    return check


# Aware only: a naive time would silently take the database session's time zone. Shared by
# every request body that dates ledger events.
OccurredAt = Annotated[AwareDatetime, AfterValidator(ledger_time_in_range("occurred_at"))]


# The points cap, occurred_at range and AwareDatetime back up API input; record_event is the authority.
class LedgerEventCreate(BaseModel):
    # No source or external_ref: an event recorded through the API is always 'manual'.
    # The sign is checked by record_event, with every other ledger rule.
    kind: ManualEventKind
    points: int = Field(ge=-MAX_POINTS, le=MAX_POINTS)
    occurred_at: OccurredAt
    note: str | None = None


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
    # Set on every event a review item's resolution wrote, with that resolution's id; undoing
    # any of them undoes every event of the same resolution.
    review_item_id: int | None
    review_resolution_id: int | None


class LedgerEventPage(BaseModel):
    """GET /api/v1/accounts/{account_id}/events response: one page, newest first."""

    events: list[LedgerEventRead]
    # Pass back as ?cursor= for the next page; null on the last page.
    next_cursor: str | None


class ReversalsRead(BaseModel):
    """POST .../reversal response: one reversal per event in the undone operation."""

    # A list even for a single event, so a transfer's two reversals fit the same shape.
    reversals: list[LedgerEventRead]
