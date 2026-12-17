"""An account's ledger events: record manual ones, list them, and undo an operation with reversals.

The ledger is append-only, so there is no update or delete; undo writes new reversal events.
Every write goes through app.ledger's write path, which applies the ledger rules. A manual event
dated at or before the account's latest snapshot is held for review instead (202, see
app/review_queue.py); undo is never held.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from fastapi.responses import JSONResponse
from psycopg import errors
from sqlalchemy import select, tuple_
from sqlalchemy.exc import IntegrityError

from app.db import DbSession
from app.ledger import LedgerRuleError, reverse_operation
from app.models import Account, LedgerEvent, ReviewItem
from app.pagination import BIGINT_MAX, decode_cursor, encode_cursor
from app.review_queue import submit_event
from app.routes.review_items import HELD_RESPONSES, held_response
from app.schemas.ledger_event import (
    LedgerEventCreate,
    LedgerEventPage,
    LedgerEventRead,
    ReversalsRead,
)

router = APIRouter(prefix="/accounts/{account_id}/events", tags=["ledger events"])

# ids are BIGINT. An id past its range would fail in Postgres as a 500, so reject it here as a 422.
AccountId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]
EventId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]


def account_not_found(account_id: int) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"Account {account_id} not found.")


@router.get("")
def list_events(
    account_id: AccountId,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> LedgerEventPage:
    """The account's events, newest first; id breaks ties between events at the same time.

    Keyset paging on (occurred_at, id), so events added meanwhile never shift or repeat a page.
    """
    if db.get(Account, account_id) is None:
        raise account_not_found(account_id)
    after = decode_cursor(cursor) if cursor is not None else None
    query = (
        select(LedgerEvent)
        .where(LedgerEvent.account_id == account_id)
        .order_by(LedgerEvent.occurred_at.desc(), LedgerEvent.id.desc())
        # One extra row says whether another page exists, without a COUNT.
        .limit(limit + 1)
    )
    if after is not None:
        query = query.where(tuple_(LedgerEvent.occurred_at, LedgerEvent.id) < after)
    events = list(db.scalars(query))
    page = events[:limit]
    next_cursor = encode_cursor(page[-1].occurred_at, page[-1].id) if len(events) > limit else None
    return LedgerEventPage(
        events=[LedgerEventRead.model_validate(event) for event in page], next_cursor=next_cursor
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=LedgerEventRead,
    responses=HELD_RESPONSES,
)
def create_event(
    account_id: AccountId, body: LedgerEventCreate, db: DbSession
) -> LedgerEventRead | JSONResponse:
    """Record a manual earn, burn, expire or adjust (201), or hold it for review (202) if it
    occurred at or before the account's latest snapshot.

    Closed accounts accept events too, so a late expiry or correction can still be recorded.
    """
    # Loaded, not left to the foreign key, since the ledger rules need the account's opened_on.
    # Accounts are never deleted (no grant), so it can't vanish before the insert.
    account = db.get(Account, account_id)
    if account is None:
        raise account_not_found(account_id)
    try:
        result = submit_event(db, account, source="manual", **body.model_dump())
    except LedgerRuleError as exc:
        # Releases the account row's lock, if submit_event took it.
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.commit()
    if isinstance(result, ReviewItem):
        return held_response(db, result)
    return LedgerEventRead.model_validate(result)


@router.post("/{event_id}/reversal", status_code=status.HTTP_201_CREATED)
def reverse_event(account_id: AccountId, event_id: EventId, db: DbSession) -> ReversalsRead:
    """Undo the whole operation the event belongs to (one event, or every leg of a transfer).

    One commit for every reversal, so the operation is undone entirely or not at all. The
    originals are never touched. Other legs may be on other accounts.
    """
    if db.get(Account, account_id) is None:
        raise account_not_found(account_id)
    original = db.get(LedgerEvent, event_id)
    # An event on another account is reported as missing, so the URL always names its owner.
    if original is None or original.account_id != account_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Event {event_id} not found on account {account_id}."
        )

    # One try for both, so a rule error and the commit's unique violation each roll back.
    try:
        reversals = reverse_operation(db, original)
        db.commit()
    except LedgerRuleError as exc:
        # reverse_operation adds nothing on a rule error; rolled back so the session is clean.
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        # The unique constraint decides, rather than checking first: two undos at once would
        # both pass a check, but only one insert wins.
        orig = exc.orig
        if isinstance(orig, errors.UniqueViolation) and (
            orig.diag.constraint_name == "uq_ledger_events_reverses_event_id"
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Event {event_id}, or another event in its operation, has already been reversed.",
            ) from exc
        raise
    return ReversalsRead(
        reversals=[LedgerEventRead.model_validate(reversal) for reversal in reversals]
    )
