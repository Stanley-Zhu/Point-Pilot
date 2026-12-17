"""An account's balance snapshots: record the balance a program reports, and list them.

Recording a snapshot also reconciles the ledger: if the ledger balance as of the snapshot's
balance_as_of differs, app.ledger.record_snapshot writes one reconciliation adjust to close the
gap. Snapshots are history, like events: there is no update or delete. Undoing the adjust goes
through the events' reversal route and leaves the snapshot in place, with adjust_reversed true
until another adjust for it (a re-decided review item's) is in force.
A snapshot older than the account's latest one is held for review instead (202, see
app/review_queue.py).
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from fastapi.responses import JSONResponse
from psycopg import errors
from sqlalchemy import ColumnElement, Select, and_, func, or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.db import DbSession
from app.ledger import LedgerRuleError
from app.models import Account, BalanceSnapshot, LedgerEvent, ReviewItem, ReviewResolution
from app.pagination import BIGINT_MAX, decode_cursor, encode_cursor
from app.review_queue import submit_snapshot
from app.routes.review_items import HELD_RESPONSES, held_response
from app.schemas.balance_snapshot import (
    BalanceSnapshotCreate,
    BalanceSnapshotPage,
    BalanceSnapshotRead,
    RecordedSnapshotRead,
)
from app.schemas.ledger_event import LedgerEventRead

router = APIRouter(prefix="/accounts/{account_id}/snapshots", tags=["balance snapshots"])

# ids are BIGINT. An id past its range would fail in Postgres as a 500, so reject it here as a 422.
AccountId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]


def account_not_found(account_id: int) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"Account {account_id} not found.")


def _adjust_for_snapshot(adjust: type[LedgerEvent]) -> ColumnElement[bool]:
    """Whether the event is a reconciliation adjust for the enclosing query's snapshot: the
    snapshot's own adjust (snapshot_id), or the +gap adjust of any resolution of the review item
    that stored it. A re-decided `adjust` can't carry snapshot_id (uq_ledger_events_snapshot_id,
    held by the undone first adjust), so it is matched by its resolution, account and date. Its
    -gap leg is dated a strictly later snapshot's balance_as_of, so the date match is exact.
    """
    stored_by = aliased(ReviewResolution)
    same_item = aliased(ReviewResolution)
    return and_(
        adjust.account_id == BalanceSnapshot.account_id,
        adjust.kind == "adjust",
        or_(
            adjust.snapshot_id == BalanceSnapshot.id,
            and_(
                adjust.occurred_at == BalanceSnapshot.balance_as_of,
                select(same_item.id)
                .join(stored_by, stored_by.review_item_id == same_item.review_item_id)
                .where(
                    stored_by.snapshot_id == BalanceSnapshot.id,
                    same_item.id == adjust.review_resolution_id,
                )
                # Two levels down from the snapshot query, past auto-correlation's reach.
                .correlate(BalanceSnapshot, adjust)
                .exists(),
            ),
        ),
    )


def snapshots_of(account_id: int) -> Select:
    """The account's snapshots, each with adjust_event_id and adjust_reversed.

    adjust_event_id is the adjust for the snapshot that is in force, else the latest one for it
    (undone), else null. adjust_reversed is true when the snapshot has had an adjust and none is
    in force, i.e. the ledger and the snapshot disagree again. Correlated subqueries, not joins,
    so each snapshot stays one row and keyset paging stays correct.
    """
    adjust = aliased(LedgerEvent)
    reversal = aliased(LedgerEvent)
    in_force = (
        select(adjust.id)
        .where(
            _adjust_for_snapshot(adjust),
            ~select(reversal.id).where(reversal.reverses_event_id == adjust.id).exists(),
        )
        .order_by(adjust.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    latest = (
        select(adjust.id)
        .where(_adjust_for_snapshot(adjust))
        .order_by(adjust.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return select(
        *BalanceSnapshot.__table__.columns,
        func.coalesce(in_force, latest).label("adjust_event_id"),
        and_(latest.is_not(None), in_force.is_(None)).label("adjust_reversed"),
    ).where(BalanceSnapshot.account_id == account_id)


@router.get("")
def list_snapshots(
    account_id: AccountId,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> BalanceSnapshotPage:
    """The account's snapshots, newest balance_as_of first; id breaks ties.

    Keyset paging on (balance_as_of, id), the same envelope and cursor as the events list.
    """
    if db.get(Account, account_id) is None:
        raise account_not_found(account_id)
    after = decode_cursor(cursor) if cursor is not None else None
    query = (
        snapshots_of(account_id)
        .order_by(BalanceSnapshot.balance_as_of.desc(), BalanceSnapshot.id.desc())
        # One extra row says whether another page exists, without a COUNT.
        .limit(limit + 1)
    )
    if after is not None:
        query = query.where(tuple_(BalanceSnapshot.balance_as_of, BalanceSnapshot.id) < after)
    rows = list(db.execute(query))
    page = rows[:limit]
    next_cursor = encode_cursor(page[-1].balance_as_of, page[-1].id) if len(rows) > limit else None
    return BalanceSnapshotPage(
        snapshots=[BalanceSnapshotRead.model_validate(row) for row in page],
        next_cursor=next_cursor,
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=RecordedSnapshotRead,
    responses=HELD_RESPONSES,
)
def create_snapshot(
    account_id: AccountId, body: BalanceSnapshotCreate, db: DbSession
) -> RecordedSnapshotRead | JSONResponse:
    """Record the balance a program reports, with a reconciliation adjust if the ledger differs
    (201), or hold it for review (202) if it is older than the account's latest snapshot.

    The snapshot and its adjust are committed together, or neither. Closed accounts accept
    snapshots too, as they accept events, so a closing statement can still correct the ledger.
    """
    # Loaded, not left to the foreign key, since the rules need the account's opened_on.
    # Accounts are never deleted (no grant), so it can't vanish before the insert.
    account = db.get(Account, account_id)
    if account is None:
        raise account_not_found(account_id)
    try:
        recorded = submit_snapshot(db, account, source="manual", **body.model_dump())
    except LedgerRuleError as exc:
        # Releases the account row's lock, if submit_snapshot took it.
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # record_snapshot writes at most one adjust for a snapshot it has just added, so this
        # shouldn't happen here; the unique constraint is what guarantees it, not that code.
        orig = exc.orig
        if isinstance(orig, errors.UniqueViolation) and (
            orig.diag.constraint_name == "uq_ledger_events_snapshot_id"
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "The snapshot already has a reconciliation adjust."
            ) from exc
        raise
    if isinstance(recorded, ReviewItem):
        return held_response(db, recorded)
    snapshot = db.execute(
        snapshots_of(account_id).where(BalanceSnapshot.id == recorded.snapshot.id)
    ).one()
    adjust = recorded.adjust
    return RecordedSnapshotRead(
        snapshot=BalanceSnapshotRead.model_validate(snapshot),
        ledger_points=recorded.ledger_points,
        adjust=LedgerEventRead.model_validate(adjust) if adjust is not None else None,
    )
