"""Ledger event request and response shapes."""

import uuid
from datetime import datetime
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

# Mirrors ck_ledger_events_kind.
LedgerEventKind = Literal[
    "earn", "burn", "transfer_in", "transfer_out", "expire", "adjust", "reversal"
]

# Mirrors ck_ledger_events_kind, minus transfers (two linked events) and reversals (their own route).
ManualEventKind = Literal["earn", "burn", "expire", "adjust"]

# Mirrors ck_ledger_events_source.
LedgerEventSource = Literal["manual", "csv", "email", "reconciliation"]

# points is BIGINT. Symmetric bounds, so negating any accepted value (a reversal) stays in range.
BIGINT_MAX = 2**63 - 1


class LedgerEventCreate(BaseModel):
    # No source or external_ref: an event recorded through the API is always 'manual'.
    kind: ManualEventKind
    points: int = Field(ge=-BIGINT_MAX, le=BIGINT_MAX)
    # Aware only: a naive time would silently take the database session's time zone.
    occurred_at: AwareDatetime
    note: str | None = None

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
