"""Loyalty accounts: one row per account you hold in a program."""

from fastapi import APIRouter, HTTPException, status
from psycopg import errors
from sqlalchemy.exc import IntegrityError

from app.db import DbSession
from app.models import Account
from app.schemas.account import AccountCreate, AccountRead

router = APIRouter(prefix="/accounts", tags=["accounts"])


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
        raise
    return AccountRead.model_validate(account)
