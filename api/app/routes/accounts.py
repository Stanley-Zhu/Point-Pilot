"""Loyalty accounts: list them, read one, and add new ones. One row per account you hold in a program."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, status
from psycopg import errors
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db import DbSession
from app.models import Account
from app.schemas.account import AccountCreate, AccountRead

router = APIRouter(prefix="/accounts", tags=["accounts"])

# ids are BIGINT. An id past its range would fail in Postgres as a 500, so reject it here as a 422.
AccountId = Annotated[int, Path(ge=1, le=2**63 - 1)]


@router.get("")
def list_accounts(db: DbSession) -> list[AccountRead]:
    """Every account, closed ones included, ordered by id.

    Single-user for now, so "the user's accounts" is every row. Closed accounts stay in the
    list with their status, as on /api/v1/balances, so an account is never hidden by closing it.
    """
    accounts = db.scalars(select(Account).order_by(Account.id))
    return [AccountRead.model_validate(account) for account in accounts]


@router.get("/{account_id}")
def get_account(account_id: AccountId, db: DbSession) -> AccountRead:
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Account {account_id} not found.")
    return AccountRead.model_validate(account)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_account(body: AccountCreate, db: DbSession) -> AccountRead:
    account = Account(**body.model_dump())
    db.add(account)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # The foreign key decides whether the program exists. 422, not 404: the URL is
        # fine, the bad value is in the request body.
        orig = exc.orig
        if isinstance(orig, errors.ForeignKeyViolation) and (
            orig.diag.constraint_name == "fk_accounts_program_id_programs"
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"Program {body.program_id} not found."
            ) from exc
        # The partial unique index decides, rather than checking first: two requests at once
        # would both pass a check, but only one insert wins. Only closed accounts don't count.
        # The message says "open", the plain opposite of closed, so it stays true for any
        # other status that holds the program, such as a future 'suspended'. It also tells
        # the user how to resolve the conflict.
        if isinstance(orig, errors.UniqueViolation) and (
            orig.diag.constraint_name == "uq_accounts_program_id_not_closed"
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Program {body.program_id} already has an open account. "
                "Close it first to add a new one.",
            ) from exc
        raise
    return AccountRead.model_validate(account)
