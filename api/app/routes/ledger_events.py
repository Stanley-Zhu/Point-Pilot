"""An account's ledger events: record manual ones, list them, and undo one with a reversal.

The ledger is append-only, so there is no update or delete; undo writes a new reversal event.
"""

import base64
import binascii
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from psycopg import errors
from sqlalchemy import func, select, tuple_
from sqlalchemy.exc import IntegrityError

from app.db import DbSession
from app.ledger import LedgerRuleError, validate_occurred_at
from app.models import Account, LedgerEvent
from app.schemas.ledger_event import LedgerEventCreate, LedgerEventPage, LedgerEventRead

router = APIRouter(prefix="/accounts/{account_id}/events", tags=["ledger events"])

# ids are BIGINT. An id past its range would fail in Postgres as a 500, so reject it here as a 422.
BIGINT_MAX = 2**63 - 1
AccountId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]
EventId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]


def account_not_found(account_id: int) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"Account {account_id} not found.")


def encode_cursor(event: LedgerEvent) -> str:
    """The last row's sort key. Opaque to clients, so its format can change without breaking them."""
    raw = f"{event.occurred_at.isoformat()}|{event.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    invalid = HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "cursor is not valid.")
    try:
        occurred_at_text, id_text = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        occurred_at = datetime.fromisoformat(occurred_at_text)
        event_id = int(id_text)
    except (binascii.Error, UnicodeError, ValueError) as exc:
        raise invalid from exc
    # A naive time would take the session's time zone, and an id past BIGINT would be a 500.
    if occurred_at.tzinfo is None or not 1 <= event_id <= BIGINT_MAX:
        raise invalid
    return occurred_at, event_id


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
    next_cursor = encode_cursor(page[-1]) if len(events) > limit else None
    return LedgerEventPage(
        events=[LedgerEventRead.model_validate(event) for event in page], next_cursor=next_cursor
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_event(account_id: AccountId, body: LedgerEventCreate, db: DbSession) -> LedgerEventRead:
    """Record a manual earn, burn, expire or adjust.

    Closed accounts accept events too, so a late expiry or correction can still be recorded.
    """
    # Loaded, not left to the foreign key, since the date check needs the account's opened_on.
    # Accounts are never deleted (no grant), so it can't vanish before the insert.
    account = db.get(Account, account_id)
    if account is None:
        raise account_not_found(account_id)
    try:
        validate_occurred_at(account, body.occurred_at)
    except LedgerRuleError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    event = LedgerEvent(account_id=account_id, source="manual", **body.model_dump())
    db.add(event)
    db.commit()
    return LedgerEventRead.model_validate(event)


@router.post("/{event_id}/reversal", status_code=status.HTTP_201_CREATED)
def reverse_event(account_id: AccountId, event_id: EventId, db: DbSession) -> LedgerEventRead:
    """Undo an event by writing its opposite; the original row is never touched."""
    if db.get(Account, account_id) is None:
        raise account_not_found(account_id)
    original = db.get(LedgerEvent, event_id)
    # An event on another account is reported as missing, so the URL always names its owner.
    if original is None or original.account_id != account_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Event {event_id} not found on account {account_id}."
        )
    if original.kind == "reversal":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Event {event_id} is a reversal; undoing a reversal is not supported.",
        )
    # Undoing one leg would leave half a transfer; whole-transfer undo belongs with transfers.
    if original.kind in ("transfer_in", "transfer_out"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Event {event_id} is one leg of a transfer; reverse the whole transfer instead.",
        )

    reversal = LedgerEvent(
        account_id=account_id,
        kind="reversal",
        points=-original.points,
        # The database clock, so occurred_at matches recorded_at for an undo made now.
        occurred_at=func.now(),
        source="manual",
        reverses_event_id=event_id,
    )
    db.add(reversal)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # The unique constraint decides, rather than checking first: two undos at once would
        # both pass a check, but only one insert wins.
        orig = exc.orig
        if isinstance(orig, errors.UniqueViolation) and (
            orig.diag.constraint_name == "uq_ledger_events_reverses_event_id"
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Event {event_id} has already been reversed."
            ) from exc
        raise
    return LedgerEventRead.model_validate(reversal)
