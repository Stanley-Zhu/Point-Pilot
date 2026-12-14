"""Transfer request and response shapes."""

import uuid

from pydantic import BaseModel, Field

from app.ledger import MAX_POINTS
from app.schemas.ledger_event import LedgerEventRead, OccurredAt

# ids are BIGINT. An id past its range would fail in Postgres as a 500, so reject it here as a 422.
BIGINT_MAX = 2**63 - 1


# The amount bounds and occurred_at range back up API input; record_transfer is the authority.
class TransferCreate(BaseModel):
    # No source: a transfer recorded through the API is always 'manual'.
    from_account_id: int = Field(ge=1, le=BIGINT_MAX)
    to_account_id: int = Field(ge=1, le=BIGINT_MAX)
    # Both positive; the out leg is stored negative. They differ when the ratio isn't 1:1.
    points_out: int = Field(gt=0, le=MAX_POINTS)
    points_in: int = Field(gt=0, le=MAX_POINTS)
    occurred_at: OccurredAt
    note: str | None = None


class TransferRead(BaseModel):
    """POST /api/v1/transfers response: the group id and both legs, out then in."""

    transfer_group_id: uuid.UUID
    events: list[LedgerEventRead]
