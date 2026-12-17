"""Balance snapshot request and response shapes."""

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

from app.ledger import MAX_POINTS, SnapshotSource
from app.schemas.ledger_event import LedgerEventRead, ledger_time_in_range

# Same window as an event's occurred_at, since it dates the reconciliation adjust.
BalanceAsOf = Annotated[AwareDatetime, AfterValidator(ledger_time_in_range("balance_as_of"))]


# The points bounds and balance_as_of range back up API input; record_snapshot is the authority.
class BalanceSnapshotCreate(BaseModel):
    # No source: a snapshot recorded through the API is always 'manual'.
    # A program never reports a negative balance.
    points: int = Field(ge=0, le=MAX_POINTS)
    balance_as_of: BalanceAsOf
    # Such as a statement or confirmation number. Not unique: balance_snapshots has no constraint.
    external_ref: str | None = None


class BalanceSnapshotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    points: int
    balance_as_of: datetime
    source: SnapshotSource
    external_ref: str | None
    # The reconciliation adjust for this snapshot that is in force: its own, or the +gap adjust
    # of a re-decided review item that stored it. Once every one is undone, the latest of them;
    # the reversal is in the account's events. Null if the ledger already agreed.
    adjust_event_id: int | None
    # True when the snapshot has had an adjust and none is in force, so the ledger and the
    # snapshot disagree again (the snapshot itself stays); false with no adjust or one in force.
    # Derived from the ledger, not stored.
    adjust_reversed: bool


class RecordedSnapshotRead(BaseModel):
    """POST /api/v1/accounts/{account_id}/snapshots response."""

    snapshot: BalanceSnapshotRead
    # The ledger balance as of balance_as_of, before the adjust: what the snapshot was compared with.
    ledger_points: int
    # Null when the ledger already agreed with the snapshot.
    adjust: LedgerEventRead | None


class BalanceSnapshotPage(BaseModel):
    """GET /api/v1/accounts/{account_id}/snapshots response: one page, newest balance_as_of first."""

    snapshots: list[BalanceSnapshotRead]
    # Pass back as ?cursor= for the next page; null on the last page.
    next_cursor: str | None
