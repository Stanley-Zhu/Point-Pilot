"""Transfers: move points from one account to another, as two linked ledger events.

A transfer is a transfer_out on the source and a transfer_in on the destination, sharing a
transfer_group_id. Undo goes through either leg's reversal route, which reverses both. A
transfer dated at or before the latest snapshot on either account is held for review instead
(202, see app/review_queue.py).
"""

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db import DbSession
from app.ledger import LedgerRuleError
from app.models import Account, ReviewItem
from app.review_queue import submit_transfer
from app.routes.review_items import HELD_RESPONSES, held_response
from app.schemas.ledger_event import LedgerEventRead
from app.schemas.transfer import TransferCreate, TransferRead

router = APIRouter(prefix="/transfers", tags=["transfers"])


def load_account(db: Session, account_id: int, field: str) -> Account:
    # Loaded, not left to the foreign key, since the ledger rules need each account's opened_on.
    # 422, not 404: the URL is fine, the bad value is in the request body.
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field}: account {account_id} not found."
        )
    return account


@router.post(
    "", status_code=status.HTTP_201_CREATED, response_model=TransferRead, responses=HELD_RESPONSES
)
def create_transfer(body: TransferCreate, db: DbSession) -> TransferRead | JSONResponse:
    """Record a manual transfer (201), or hold it for review as one item (202) if it occurred at
    or before the latest snapshot on either account. Both legs are committed together, or neither.

    record_transfer's rules apply either way: active accounts on different programs, a ratio for
    the pair that points_in matches, and a source balance that covers points_out.
    """
    from_account = load_account(db, body.from_account_id, "from_account_id")
    to_account = load_account(db, body.to_account_id, "to_account_id")
    try:
        transfer = submit_transfer(
            db,
            from_account,
            to_account,
            points_out=body.points_out,
            points_in=body.points_in,
            occurred_at=body.occurred_at,
            source="manual",
            note=body.note,
            bonus_percent=body.bonus_percent,
        )
    except LedgerRuleError as exc:
        # Releases the accounts' locks, if submit_transfer took them.
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.commit()
    if isinstance(transfer, ReviewItem):
        return held_response(db, transfer)
    return TransferRead(
        transfer_group_id=transfer.transfer_group_id,
        events=[LedgerEventRead.model_validate(leg) for leg in (transfer.out_leg, transfer.in_leg)],
    )
