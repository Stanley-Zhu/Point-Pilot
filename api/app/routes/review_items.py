"""The review queue: list the snapshots, events and transfers held for review, read one, and
resolve it.

POST /accounts/{id}/snapshots, POST /accounts/{id}/events and POST /transfers hold a request
dated behind an account's latest snapshot instead of writing it, and answer 202 with the item
(held_response, below). Items are never edited or deleted: resolving one adds a resolution, and
whatever it writes goes through app.review_queue.resolve and the ledger's write path. Once every
event of an item's resolution has been undone, the item is pending again and can be resolved
anew; each earlier resolution stays on the item, in previous_resolutions.
"""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from psycopg import errors
from sqlalchemy import ColumnElement, and_, or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.db import DbSession
from app.ledger import LedgerRuleError
from app.models import (
    Account,
    BalanceSnapshot,
    LedgerEvent,
    Program,
    ReviewItem,
    ReviewResolution,
)
from app.pagination import BIGINT_MAX, decode_cursor, encode_cursor
from app.review_queue import (
    AlreadyResolvedError,
    HeldEvent,
    HeldSnapshot,
    HeldTransfer,
    allowed_actions,
    as_held,
    is_undone,
    offsets_for,
    resolve,
    snapshot_gap,
    status_of,
)
from app.schemas.ledger_event import LedgerEventRead
from app.schemas.review_item import (
    BackdatedPreviewRead,
    ConflictRead,
    EventReviewItemRead,
    OffsetRead,
    ResolutionRead,
    ReviewAccountRead,
    ReviewItemPage,
    ReviewItemRead,
    ReviewResolutionCreate,
    ReviewStatusFilter,
    SnapshotPreviewRead,
    SnapshotReviewItemRead,
    TransferReviewItemRead,
)

router = APIRouter(prefix="/review-items", tags=["review items"])

# ids are BIGINT. An id past its range would fail in Postgres as a 500, so reject it here as a 422.
ReviewItemId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]

# For the routes that may hold their request, so the docs show the 202 body.
HELD_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_202_ACCEPTED: {
        "model": ReviewItemRead,
        "description": "Held for review, not written: it is dated at or before (for a snapshot, "
        "before) the account's latest snapshot. Resolve it through /review-items.",
    }
}


def held_response(db: Session, item: ReviewItem) -> JSONResponse:
    """The 202 a route returns, after committing, for a request it held instead of writing."""
    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content=jsonable_encoder(read_review_items(db, [item])[0]),
    )


def read_review_items(
    db: Session, items: list[ReviewItem]
) -> list[SnapshotReviewItemRead | EventReviewItemRead | TransferReviewItemRead]:
    """Each item with what the screen needs to explain it, in a few queries for the whole page.

    Previews are computed per pending item, from the ledger as it is now.
    """
    item_ids = [item.id for item in items]
    resolutions: dict[int, list[ReviewResolution]] = {}
    # In id order, which is the order they were decided in: each supersedes an earlier one.
    for resolution in db.scalars(
        select(ReviewResolution)
        .where(ReviewResolution.review_item_id.in_(item_ids))
        .order_by(ReviewResolution.id)
    ):
        resolutions.setdefault(resolution.review_item_id, []).append(resolution)
    events: dict[int, list[LedgerEvent]] = {}
    for event in db.scalars(
        select(LedgerEvent)
        .where(LedgerEvent.review_item_id.in_(item_ids))
        .order_by(LedgerEvent.id)
    ):
        # The query only returns events with a review_resolution_id (set with review_item_id).
        events.setdefault(event.review_resolution_id or 0, []).append(event)
    reversed_ids = set(
        db.scalars(
            select(LedgerEvent.reverses_event_id).where(
                LedgerEvent.reverses_event_id.in_(
                    [event.id for group in events.values() for event in group]
                )
            )
        )
    )
    account_ids = {item.account_id for item in items} | {
        item.to_account_id for item in items if item.to_account_id is not None
    }
    accounts = {
        row.account_id: ReviewAccountRead.model_validate(row, from_attributes=True)
        for row in db.execute(
            select(
                Account.id.label("account_id"),
                Account.program_id,
                Program.name.label("program_name"),
                Program.currency_name,
            )
            .join(Program, Program.id == Account.program_id)
            .where(Account.id.in_(account_ids))
        )
    }
    snapshot_ids = {
        snapshot_id
        for item in items
        for snapshot_id in (item.held_by_snapshot_id, item.to_held_by_snapshot_id)
        if snapshot_id is not None
    } | {
        resolution.snapshot_id
        for group in resolutions.values()
        for resolution in group
        if resolution.snapshot_id is not None
    }
    snapshots = {
        snapshot.id: snapshot
        for snapshot in db.scalars(
            select(BalanceSnapshot).where(BalanceSnapshot.id.in_(snapshot_ids))
        )
    }

    def read_resolution(resolution: ReviewResolution, stored_id: int | None) -> ResolutionRead:
        written = events.get(resolution.id, [])
        return ResolutionRead(
            id=resolution.id,
            action=resolution.action,  # type: ignore[arg-type]  # ck_review_resolutions_action
            resolved_at=resolution.resolved_at,
            # A re-decision reuses the snapshot the first resolution stored; dismiss has none.
            snapshot_id=stored_id if resolution.action in ("adjust", "history") else None,
            events=[LedgerEventRead.model_validate(event) for event in written],
            events_reversed=is_undone(written, reversed_ids),
        )

    reads = []
    for item in items:
        history = resolutions.get(item.id, [])
        # The one no other supersedes, as in app.review_queue.current_resolution.
        superseded = {r.supersedes_resolution_id for r in history}
        current = next((r for r in history if r.id not in superseded), None)
        undone = current is not None and is_undone(events.get(current.id, []), reversed_ids)
        in_force = current if current is not None and not undone else None
        stored_id = next((r.snapshot_id for r in history if r.snapshot_id is not None), None)
        account_ids_of_item = [item.account_id] + (
            [item.to_account_id] if item.to_account_id is not None else []
        )
        held_by = [
            snapshots[snapshot_id]
            for snapshot_id in (item.held_by_snapshot_id, item.to_held_by_snapshot_id)
            if snapshot_id is not None
        ]
        conflicts = [
            ConflictRead(
                account_id=snapshot.account_id,
                snapshot_id=snapshot.id,
                points=snapshot.points,
                balance_as_of=snapshot.balance_as_of,
            )
            for snapshot in held_by
        ]
        common = {
            "id": item.id,
            "status": status_of(current, undone),
            "created_at": item.created_at,
            "accounts": [accounts[account_id] for account_id in account_ids_of_item],
            "conflicts": conflicts,
            "allowed_actions": (
                list(allowed_actions(item.kind, stored_id)) if in_force is None else []
            ),
            "resolution": read_resolution(in_force, stored_id) if in_force is not None else None,
            "previous_resolutions": [
                read_resolution(resolution, stored_id)
                for resolution in history
                if resolution is not in_force
            ],
        }
        stored = snapshots[stored_id] if stored_id is not None else None
        reads.append(_read_by_kind(db, item, common, pending=in_force is None, stored=stored))
    return reads


def _read_by_kind(
    db: Session,
    item: ReviewItem,
    common: dict[str, Any],
    *,
    pending: bool,
    stored: BalanceSnapshot | None,
) -> SnapshotReviewItemRead | EventReviewItemRead | TransferReviewItemRead:
    account = db.get_one(Account, item.account_id)
    if item.kind == "snapshot":
        held_snapshot = HeldSnapshot.model_validate(item.request)
        snapshot_preview = None
        if pending:
            # Against the stored snapshot once there is one, as a re-decision's adjust would be.
            gap = snapshot_gap(db, account, as_held(stored) if stored else held_snapshot)
            snapshot_preview = SnapshotPreviewRead(
                ledger_points=gap.ledger_points,
                gap=gap.gap,
                next_snapshot_id=gap.next_snapshot.id if gap.next_snapshot else None,
                next_balance_as_of=gap.next_snapshot.balance_as_of if gap.next_snapshot else None,
            )
        return SnapshotReviewItemRead(
            **common, kind="snapshot", request=held_snapshot, preview=snapshot_preview
        )
    if item.kind == "event":
        held_event = HeldEvent.model_validate(item.request)
        legs = [(account, held_event.points)]
        return EventReviewItemRead(
            **common,
            kind="event",
            request=held_event,
            preview=_backdated_preview(db, legs, held_event.occurred_at) if pending else None,
        )
    held_transfer = HeldTransfer.model_validate(item.request)
    to_account = db.get_one(Account, held_transfer.to_account_id)
    legs = [(account, -held_transfer.points_out), (to_account, held_transfer.points_in)]
    return TransferReviewItemRead(
        **common,
        kind="transfer",
        request=held_transfer,
        preview=_backdated_preview(db, legs, held_transfer.occurred_at) if pending else None,
    )


def _backdated_preview(
    db: Session, legs: list[tuple[Account, int]], occurred_at: Any
) -> BackdatedPreviewRead:
    return BackdatedPreviewRead(
        offsets=[
            OffsetRead(
                account_id=offset.account.id,
                points=offset.points,
                occurred_at=offset.snapshot.balance_as_of,
                snapshot_id=offset.snapshot.id,
            )
            for offset in offsets_for(db, legs, occurred_at)
        ]
    )


def item_not_found(item_id: int) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"Review item {item_id} not found.")


@router.get("")
def list_review_items(
    db: DbSession,
    status_filter: Annotated[ReviewStatusFilter, Query(alias="status")] = "pending",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> ReviewItemPage:
    """Review items with the given status (pending by default, or `all`), newest first; id
    breaks ties.

    Keyset paging on (created_at, id), the same envelope and cursor as the events list.
    """
    after = decode_cursor(cursor) if cursor is not None else None
    current = aliased(ReviewResolution)
    later = aliased(ReviewResolution)
    query = (
        select(ReviewItem)
        # The item's current resolution: the one no later resolution supersedes, if any.
        .outerjoin(
            current,
            and_(
                current.review_item_id == ReviewItem.id,
                ~select(later.id).where(later.supersedes_resolution_id == current.id).exists(),
            ),
        )
        .order_by(ReviewItem.created_at.desc(), ReviewItem.id.desc())
        # One extra row says whether another page exists, without a COUNT.
        .limit(limit + 1)
    )
    undone = _all_events_undone(current)
    if status_filter == "pending":
        query = query.where(or_(current.id.is_(None), undone))
    elif status_filter == "dismissed":
        # Dismiss writes nothing, so a dismissal is never undone.
        query = query.where(current.action == "dismiss")
    elif status_filter == "resolved":
        # A never-resolved item's action is NULL, which <> leaves out too.
        query = query.where(current.action != "dismiss", ~undone)
    if after is not None:
        query = query.where(tuple_(ReviewItem.created_at, ReviewItem.id) < after)
    items = list(db.scalars(query))
    page = items[:limit]
    next_cursor = encode_cursor(page[-1].created_at, page[-1].id) if len(items) > limit else None
    return ReviewItemPage(review_items=read_review_items(db, page), next_cursor=next_cursor)


def _all_events_undone(resolution: type[ReviewResolution]) -> ColumnElement[bool]:
    """SQL for app.review_queue.is_undone: the resolution wrote at least one event, and every
    one of them has a reversal."""
    written = aliased(LedgerEvent)
    live = aliased(LedgerEvent)
    reversal = aliased(LedgerEvent)
    return and_(
        select(written.id).where(written.review_resolution_id == resolution.id).exists(),
        ~select(live.id)
        .where(
            live.review_resolution_id == resolution.id,
            ~select(reversal.id).where(reversal.reverses_event_id == live.id).exists(),
        )
        .exists(),
    )


@router.get("/{item_id}", response_model=ReviewItemRead)
def get_review_item(item_id: ReviewItemId, db: DbSession) -> Any:
    item = db.get(ReviewItem, item_id)
    if item is None:
        raise item_not_found(item_id)
    return read_review_items(db, [item])[0]


@router.post(
    "/{item_id}/resolution", status_code=status.HTTP_201_CREATED, response_model=ReviewItemRead
)
def resolve_review_item(item_id: ReviewItemId, body: ReviewResolutionCreate, db: DbSession) -> Any:
    """Resolve a pending item with one action, writing what it calls for in one transaction.

    Pending includes an item whose last resolution's events have all been undone: the new
    resolution supersedes it. Returns the item, now resolved (or dismissed), with the events its
    resolution wrote. The held request is checked again first, since its accounts may have
    changed: a rule it now breaks is a 422 and the item stays pending.
    """
    item = db.get(ReviewItem, item_id)
    if item is None:
        raise item_not_found(item_id)
    # One try for both, so a rule error and the commit's unique violation each roll back.
    try:
        resolve(db, item, body.action)
        db.commit()
    except LedgerRuleError as exc:
        # Releases any account locks resolve took.
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except AlreadyResolvedError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        # The database decides, rather than the check in resolve: two decisions at once could
        # both pass it, but only one can be the first resolution, or supersede a given one.
        orig = exc.orig
        if isinstance(orig, errors.UniqueViolation) and orig.diag.constraint_name in (
            "uq_review_resolutions_review_item_id_first",
            "uq_review_resolutions_supersedes_resolution_id",
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Review item {item_id} has already been resolved."
            ) from exc
        raise
    return read_review_items(db, [item])[0]
