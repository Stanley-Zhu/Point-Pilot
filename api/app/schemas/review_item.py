"""Review item request and response shapes.

A review item is a held snapshot, event or transfer (see app/review_queue.py). Its read shape is
a union on `kind`, so each kind carries its own `request` and `preview` shapes.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.review_queue import (
    HeldEvent,
    HeldSnapshot,
    HeldTransfer,
    ReviewAction,
    ReviewStatus,
)
from app.schemas.ledger_event import LedgerEventRead

# The ?status= filter of the list: one status, or every item.
ReviewStatusFilter = Literal["pending", "resolved", "dismissed", "all"]


class ReviewResolutionCreate(BaseModel):
    """POST /api/v1/review-items/{id}/resolution body."""

    # Which actions fit depends on the item's kind (see allowed_actions); others are a 422.
    action: ReviewAction


class ReviewAccountRead(BaseModel):
    """An account the held request is on, with its program, so the screen can name it."""

    account_id: int
    program_id: int
    program_name: str
    currency_name: str


class ConflictRead(BaseModel):
    """The snapshot a request was held against: the account's latest one when it was held."""

    account_id: int
    snapshot_id: int
    points: int
    balance_as_of: datetime


class ResolutionRead(BaseModel):
    id: int
    action: ReviewAction
    resolved_at: datetime
    # The item's stored snapshot, for adjust and history: the one this resolution stored, or for
    # a re-decision, the one an earlier resolution stored and this one reused. Null otherwise.
    snapshot_id: int | None
    # Every ledger event the resolution wrote, oldest id first; empty for dismiss and history,
    # or an adjust with no gap. They are one operation: undoing any undoes all.
    events: list[LedgerEventRead]
    # True once every one of those events has been undone, which puts the item back to pending;
    # always true in previous_resolutions, never with no events. Derived, not stored.
    events_reversed: bool


class SnapshotPreviewRead(BaseModel):
    """What resolving a pending snapshot item as `adjust` would write, computed when read."""

    # The ledger balance as of the held snapshot's balance_as_of, now.
    ledger_points: int
    # The held snapshot's points minus ledger_points. `adjust` writes +gap dated its
    # balance_as_of and -gap dated next_balance_as_of; nothing when 0.
    gap: int
    # The first later snapshot on the account, where the -gap adjust lands.
    next_snapshot_id: int | None
    next_balance_as_of: datetime | None


class OffsetRead(BaseModel):
    """One adjust that resolving as `already_counted` would write."""

    account_id: int
    # Minus the leg's points on that account.
    points: int
    # Dated the balance_as_of of the first snapshot at or after the held occurred_at: the one
    # that already counted it.
    occurred_at: datetime
    snapshot_id: int


class BackdatedPreviewRead(BaseModel):
    """What resolving a pending event or transfer item as `already_counted` would add, besides
    the request itself, computed when read. `missing` adds the request alone."""

    offsets: list[OffsetRead]


class ReviewItemBase(BaseModel):
    id: int
    status: ReviewStatus
    created_at: datetime
    # The request's account, or a transfer's from then to account.
    accounts: list[ReviewAccountRead]
    # The snapshot(s) it was held against: one, or one per transfer leg that conflicted.
    conflicts: list[ConflictRead]
    # The actions POST .../resolution accepts now; empty once resolved or dismissed. A snapshot
    # item whose snapshot an earlier resolution stored no longer offers dismiss.
    allowed_actions: list[ReviewAction]
    # The resolution in force; null while pending, including once every event of the item's
    # last resolution has been undone.
    resolution: ResolutionRead | None
    # Resolutions whose events were all undone, oldest first; each re-opened the item. Empty
    # for an item decided once (or never).
    previous_resolutions: list[ResolutionRead]


class SnapshotReviewItemRead(ReviewItemBase):
    """An older snapshot, held because the account has a later one."""

    kind: Literal["snapshot"]
    request: HeldSnapshot
    # Null once resolved or dismissed.
    preview: SnapshotPreviewRead | None


class EventReviewItemRead(ReviewItemBase):
    """A manual event dated at or before the account's latest snapshot."""

    kind: Literal["event"]
    request: HeldEvent
    preview: BackdatedPreviewRead | None


class TransferReviewItemRead(ReviewItemBase):
    """A transfer dated at or before the latest snapshot on either account; held as one item."""

    kind: Literal["transfer"]
    request: HeldTransfer
    preview: BackdatedPreviewRead | None


ReviewItemRead = Annotated[
    SnapshotReviewItemRead | EventReviewItemRead | TransferReviewItemRead,
    Field(discriminator="kind"),
]


class ReviewItemPage(BaseModel):
    """GET /api/v1/review-items response: one page, newest first."""

    review_items: list[ReviewItemRead]
    # Pass back as ?cursor= for the next page; null on the last page.
    next_cursor: str | None
