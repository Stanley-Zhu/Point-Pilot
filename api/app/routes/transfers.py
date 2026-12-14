"""Transfers: move points from one account to another, as two linked ledger events.

A transfer is a transfer_out on the source and a transfer_in on the destination, sharing a
transfer_group_id. Undo goes through either leg's reversal route, which reverses both.
"""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.orm import Session

from app.db import DbSession
from app.ledger import LedgerRuleError, record_transfer
from app.models import Account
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


@router.post("", status_code=status.HTTP_201_CREATED)
def create_transfer(body: TransferCreate, db: DbSession) -> TransferRead:
    """Record a manual transfer. Both legs are committed together, or neither.

    record_transfer applies the rules: active accounts on different programs, a ratio for the
    pair that points_in matches, and a source balance that covers points_out.
    """
    from_account = load_account(db, body.from_account_id, "from_account_id")
    to_account = load_account(db, body.to_account_id, "to_account_id")
    try:
        transfer = record_transfer(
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
        # Releases the source row's lock, if the balance check took it.
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.commit()
    return TransferRead(
        transfer_group_id=transfer.transfer_group_id,
        events=[LedgerEventRead.model_validate(leg) for leg in (transfer.out_leg, transfer.in_leg)],
    )
