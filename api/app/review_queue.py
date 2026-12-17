"""The review queue: ledger writes dated behind an account's latest snapshot, held for Stanley to
resolve by hand, and the resolutions that finally write them.

A snapshot records what the program reported, and its reconciliation adjust brought the ledger
in line with it. A request dated at or before it would either count again something the program
had already counted, or rewrite history behind it, and only Stanley knows which. So instead of
writing it, the submit_* functions hold such a request as a ReviewItem; resolve() later writes
what he decides. Requests dated after every snapshot, and every request on an account with no
snapshots, are written straight away, as before. Undo (reversals) is never held.

Every check still runs before a request is held, so only a request that would otherwise have been
written is held, and runs again at resolve time, since the accounts may have changed meanwhile.
Every event is built by app.ledger's _build_event (or _build_transfer), and everything one
resolution writes carries its review_item_id and review_resolution_id, so undoing any of it
undoes all of it (app.ledger.operation_of).

Once every event a resolution wrote has been undone, its item is pending again and can be
resolved anew: the new resolution supersedes the undone one, which stays as history. A
resolution that wrote nothing (dismiss, history, an adjust with no gap) can't be undone, so it
is final. Nothing here commits: callers commit. Plain Python, not HTTP.
"""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Literal, NamedTuple, TypedDict

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.ledger import (
    LedgerEventKind,
    LedgerEventSource,
    LedgerRuleError,
    RecordedSnapshot,
    RecordedTransfer,
    SnapshotSource,
    _build_event,
    _build_transfer,
    balance_at,
    check_gap,
    check_snapshot_fields,
    latest_snapshot,
    lock_accounts,
    record_snapshot,
)
from app.models import Account, BalanceSnapshot, LedgerEvent, ReviewItem, ReviewResolution

# Mirrors ck_review_items_kind.
ReviewItemKind = Literal["snapshot", "event", "transfer"]
# Mirrors ck_review_resolutions_action.
ReviewAction = Literal["adjust", "history", "missing", "already_counted", "dismiss"]
# Not stored: derived from the item's current resolution (none yet or undone, a dismissal, or any
# other action).
ReviewStatus = Literal["pending", "resolved", "dismissed"]

ACTIONS_BY_KIND: dict[str, tuple[ReviewAction, ...]] = {
    # An older snapshot: correct history between it and the next snapshot, keep it as a record
    # only, or drop it.
    "snapshot": ("adjust", "history", "dismiss"),
    # A backdated write: the program never counted it, it had already counted it, or drop it.
    "event": ("missing", "already_counted", "dismiss"),
    "transfer": ("missing", "already_counted", "dismiss"),
}


# The held requests, as stored in review_items.request. Lax, not strict like app.ledger's field
# models: they are read back from JSON (dates as strings), and every value is checked again by
# the ledger's write path when the item is resolved.
class HeldSnapshot(BaseModel):
    """A held snapshot: record_snapshot's arguments."""

    model_config = ConfigDict(frozen=True)

    points: int
    balance_as_of: datetime
    source: SnapshotSource
    external_ref: str | None


class HeldEvent(BaseModel):
    """A held single event: record_event's arguments."""

    model_config = ConfigDict(frozen=True)

    kind: LedgerEventKind
    points: int
    occurred_at: datetime
    source: LedgerEventSource
    note: str | None


class HeldTransfer(BaseModel):
    """A held transfer: record_transfer's arguments, the accounts by id."""

    model_config = ConfigDict(frozen=True)

    from_account_id: int
    to_account_id: int
    points_out: int
    points_in: int
    occurred_at: datetime
    source: LedgerEventSource
    note: str | None
    bonus_percent: int


class AlreadyResolvedError(Exception):
    """The item has a resolution in force: one that wrote nothing, or whose events aren't all
    undone. The message is safe to show the user."""


def is_undone(events: Sequence[LedgerEvent], reversed_ids: Collection[int]) -> bool:
    """Whether every event a resolution wrote has been undone, which re-opens its item. One that
    wrote none can't be undone, so it is never undone: it stays final."""
    return bool(events) and all(event.id in reversed_ids for event in events)


def status_of(resolution: ReviewResolution | None, undone: bool = False) -> ReviewStatus:
    """From the item's current resolution, and whether is_undone holds for it."""
    if resolution is None or undone:
        return "pending"
    return "dismissed" if resolution.action == "dismiss" else "resolved"


def allowed_actions(kind: str, stored_snapshot_id: int | None) -> tuple[ReviewAction, ...]:
    """The actions a pending item of this kind takes. Once an earlier resolution of a snapshot
    item has stored its snapshot, `dismiss` no longer fits: snapshots are never deleted, so it
    would leave the stored snapshot behind."""
    actions = ACTIONS_BY_KIND[kind]
    if stored_snapshot_id is None:
        return actions
    return tuple(action for action in actions if action != "dismiss")


def as_held(snapshot: BalanceSnapshot) -> HeldSnapshot:
    """A stored snapshot in the held shape, so a re-decision works from what was stored."""
    return HeldSnapshot(
        points=snapshot.points,
        balance_as_of=snapshot.balance_as_of,
        source=snapshot.source,  # type: ignore[arg-type]  # ck_balance_snapshots_source
        external_ref=snapshot.external_ref,
    )


# Holding


def submit_snapshot(
    db: Session,
    account: Account,
    *,
    points: int,
    balance_as_of: datetime,
    source: SnapshotSource,
    external_ref: str | None = None,
) -> RecordedSnapshot | ReviewItem:
    """Record the snapshot (record_snapshot), or hold it if it is older than the account's
    latest snapshot. One as of the same time as the latest is recorded, as before.

    Every snapshot rule runs first, the gap cap included, so only a snapshot record_snapshot
    would have accepted at its date is held. Raises LedgerRuleError with nothing added.
    """
    fields = check_snapshot_fields(
        account,
        points=points,
        balance_as_of=balance_as_of,
        source=source,
        external_ref=external_ref,
    )
    # Locked before the latest snapshot is read, so one committed meanwhile can't be missed.
    lock_accounts(db, account)
    latest = latest_snapshot(db, account)
    if latest is None or fields.balance_as_of >= latest.balance_as_of:
        return record_snapshot(db, account, **fields.model_dump())
    ledger_points = balance_at(db, account, fields.balance_as_of)
    check_gap(account, fields.points - ledger_points, ledger_points)
    return _hold(db, "snapshot", account, HeldSnapshot(**fields.model_dump()), latest)


def submit_event(
    db: Session,
    account: Account,
    *,
    kind: LedgerEventKind,
    points: int,
    occurred_at: datetime,
    source: LedgerEventSource,
    note: str | None = None,
) -> LedgerEvent | ReviewItem:
    """Add one event, or hold it if it occurred at or before the account's latest snapshot.

    Takes the account's lock, like snapshots, so an event can't land behind a snapshot that is
    being reconciled at the same moment (which would count it twice). Raises LedgerRuleError
    with nothing added.
    """
    # Every rule is checked before the lock; the event is the one record_event would add.
    event = _build_event(
        account, kind=kind, points=points, occurred_at=occurred_at, source=source, note=note
    )
    lock_accounts(db, account)
    latest = latest_snapshot(db, account)
    if latest is None or occurred_at > latest.balance_as_of:
        db.add(event)
        return event
    held = HeldEvent(kind=kind, points=points, occurred_at=occurred_at, source=source, note=note)
    return _hold(db, "event", account, held, latest)


def submit_transfer(
    db: Session,
    from_account: Account,
    to_account: Account,
    *,
    points_out: int,
    points_in: int,
    occurred_at: datetime,
    source: LedgerEventSource,
    note: str | None = None,
    bonus_percent: int = 0,
) -> RecordedTransfer | ReviewItem:
    """Add a transfer's two legs, or hold the whole transfer as one item if it occurred at or
    before the latest snapshot on either account.

    Every record_transfer rule runs first, the source balance check included. Raises
    LedgerRuleError with nothing added.
    """
    # Both, in id order, before either latest snapshot is read; _build_transfer's own lock on
    # the source is then already held.
    lock_accounts(db, from_account, to_account)
    transfer = _build_transfer(
        db,
        from_account,
        to_account,
        points_out=points_out,
        points_in=points_in,
        occurred_at=occurred_at,
        source=source,
        note=note,
        bonus_percent=bonus_percent,
    )
    from_held_by = _held_by(db, from_account, occurred_at)
    to_held_by = _held_by(db, to_account, occurred_at)
    if from_held_by is None and to_held_by is None:
        db.add_all([transfer.out_leg, transfer.in_leg])
        return transfer
    held = HeldTransfer(
        from_account_id=from_account.id,
        to_account_id=to_account.id,
        points_out=points_out,
        points_in=points_in,
        occurred_at=occurred_at,
        source=source,
        note=note,
        bonus_percent=bonus_percent,
    )
    return _hold(
        db, "transfer", from_account, held, from_held_by, to_account=to_account, to_held_by=to_held_by
    )


def _held_by(db: Session, account: Account, occurred_at: datetime) -> BalanceSnapshot | None:
    """The account's latest snapshot if it is dated at or after occurred_at, else None."""
    latest = latest_snapshot(db, account)
    return latest if latest is not None and occurred_at <= latest.balance_as_of else None


def _hold(
    db: Session,
    kind: ReviewItemKind,
    account: Account,
    request: BaseModel,
    held_by: BalanceSnapshot | None,
    *,
    to_account: Account | None = None,
    to_held_by: BalanceSnapshot | None = None,
) -> ReviewItem:
    item = ReviewItem(
        kind=kind,
        account_id=account.id,
        to_account_id=to_account.id if to_account is not None else None,
        request=request.model_dump(mode="json"),
        held_by_snapshot_id=held_by.id if held_by is not None else None,
        to_held_by_snapshot_id=to_held_by.id if to_held_by is not None else None,
    )
    db.add(item)
    # For its id, which the caller returns.
    db.flush()
    return item


# What a resolution would write, also shown as a preview on pending items


class SnapshotGap(NamedTuple):
    """What resolving an older snapshot as `adjust` writes: +gap dated the snapshot's
    balance_as_of and -gap dated next_snapshot's, or nothing when gap is 0."""

    # The ledger balance as of the held snapshot's balance_as_of, now.
    ledger_points: int
    gap: int
    # The first snapshot dated after it, which already reconciled the ledger from then on.
    next_snapshot: BalanceSnapshot | None


def snapshot_gap(db: Session, account: Account, held: HeldSnapshot) -> SnapshotGap:
    ledger_points = balance_at(db, account, held.balance_as_of)
    next_snapshot = db.scalar(
        select(BalanceSnapshot)
        .where(
            BalanceSnapshot.account_id == account.id,
            BalanceSnapshot.balance_as_of > held.balance_as_of,
        )
        .order_by(BalanceSnapshot.balance_as_of, BalanceSnapshot.id)
        .limit(1)
    )
    return SnapshotGap(ledger_points, held.points - ledger_points, next_snapshot)


class Offset(NamedTuple):
    """One adjust that resolving a backdated write as `already_counted` writes."""

    account: Account
    # Minus the write's points on that account, so its current balance doesn't change.
    points: int
    # The first snapshot on the account at or after the write: the one that already counted it.
    # The adjust is dated its balance_as_of.
    snapshot: BalanceSnapshot


def offsets_for(
    db: Session, legs: list[tuple[Account, int]], occurred_at: datetime
) -> list[Offset]:
    """An offset for each (account, points) leg that a snapshot has already counted. A leg whose
    account has no snapshot at or after occurred_at gets none: nothing counted it yet."""
    offsets = []
    for account, points in legs:
        snapshot = db.scalar(
            select(BalanceSnapshot)
            .where(
                BalanceSnapshot.account_id == account.id,
                BalanceSnapshot.balance_as_of >= occurred_at,
            )
            .order_by(BalanceSnapshot.balance_as_of, BalanceSnapshot.id)
            .limit(1)
        )
        if snapshot is not None:
            offsets.append(Offset(account, -points, snapshot))
    return offsets


# Resolving


def current_resolution(db: Session, item: ReviewItem) -> ReviewResolution | None:
    """The item's resolution that no later one supersedes, or None if it has never been
    resolved. The constraints on review_resolutions allow at most one."""
    later = aliased(ReviewResolution)
    return db.scalar(
        select(ReviewResolution).where(
            ReviewResolution.review_item_id == item.id,
            ~select(later.id).where(later.supersedes_resolution_id == ReviewResolution.id).exists(),
        )
    )


def stored_snapshot(db: Session, item: ReviewItem) -> BalanceSnapshot | None:
    """The snapshot an earlier resolution of the item stored, if any. Only a snapshot item's
    first resolution can store one: every later one reuses it."""
    return db.scalar(
        select(BalanceSnapshot)
        .join(ReviewResolution, ReviewResolution.snapshot_id == BalanceSnapshot.id)
        .where(ReviewResolution.review_item_id == item.id)
    )


def events_of(db: Session, resolution: ReviewResolution) -> list[LedgerEvent]:
    """Every event the resolution wrote, oldest id first."""
    return list(
        db.scalars(
            select(LedgerEvent)
            .where(LedgerEvent.review_resolution_id == resolution.id)
            .order_by(LedgerEvent.id)
        )
    )


def reversed_ids_of(db: Session, events: Sequence[LedgerEvent]) -> set[int]:
    """The ids among these events that have been undone."""
    return set(
        db.scalars(
            select(LedgerEvent.reverses_event_id).where(
                LedgerEvent.reverses_event_id.in_([event.id for event in events])
            )
        )
    )


def resolve(db: Session, item: ReviewItem, action: str) -> ReviewResolution:
    """Resolve a pending item (never resolved, or its resolution fully undone), adding the
    resolution and whatever it writes. The caller commits.

    Raises LedgerRuleError if the action doesn't fit the item, or the held request now breaks a
    ledger rule (the item stays pending, and nothing is added), and AlreadyResolvedError if the
    item has a resolution in force. The constraints on review_resolutions are what guarantee one
    current resolution per item: two decisions at once can both pass the checks here (if they
    don't take the account locks, say), but the second insert fails.
    """
    allowed = ACTIONS_BY_KIND[item.kind]
    if action not in allowed:
        raise LedgerRuleError(
            f"action must be one of {', '.join(allowed)} for a {item.kind} review item."
        )
    accounts = [db.get_one(Account, item.account_id)]
    if item.to_account_id is not None:
        accounts.append(db.get_one(Account, item.to_account_id))
    # Before the item's resolutions are read, so two decisions on it run one after the other
    # and the second sees the first, and is refused here with a clear message. The item's
    # accounts, since every resolution needs their locks anyway; the item's own row can't be
    # locked, since SELECT ... FOR UPDATE needs an UPDATE grant on review_items.
    lock_accounts(db, *accounts)
    current = current_resolution(db, item)
    if current is not None:
        _check_undone(db, item, current)
    stored = stored_snapshot(db, item) if item.kind == "snapshot" else None
    if stored is not None and action not in allowed_actions(item.kind, stored.id):
        raise LedgerRuleError(
            f"action must be adjust or history: an earlier resolution of review item {item.id} "
            f"stored snapshot {stored.id}, which can't be removed."
        )
    supersedes = current.id if current is not None else None
    # A savepoint, so a rule the held request now breaks leaves nothing behind: the resolution
    # is added before the events, which carry its id.
    with db.begin_nested():
        if action == "dismiss":
            return _add_resolution(db, item, action, supersedes)
        if item.kind == "snapshot":
            return _resolve_snapshot(db, item, action, supersedes, stored)
        if item.kind == "event":
            return _resolve_event(db, item, action, supersedes)
        return _resolve_transfer(db, item, action, supersedes)


def _check_undone(db: Session, item: ReviewItem, current: ReviewResolution) -> None:
    """Raise AlreadyResolvedError unless every event the current resolution wrote is undone."""
    events = events_of(db, current)
    reversed_ids = reversed_ids_of(db, events)
    if is_undone(events, reversed_ids):
        return
    if not events:
        raise AlreadyResolvedError(
            f"Review item {item.id} has already been {status_of(current)}."
        )
    # Advice that only makes sense for a resolution undone not at all: a partly undone one
    # can't be finished through the API, since undo would refuse its reversed events. That state
    # is unreachable today (reverse_operation always reverses a whole resolution), and the
    # planned follow-up making the record_* functions private keeps any other writer from
    # reversing one event alone.
    live = ", ".join(
        f"event {event.id} on account {event.account_id}"
        for event in events
        if event.id not in reversed_ids
    )
    raise AlreadyResolvedError(
        f"Review item {item.id} has already been resolved. To decide it again, first undo "
        f"{live} (undoing one undoes every event of the resolution)."
    )


def _add_resolution(
    db: Session,
    item: ReviewItem,
    action: str,
    supersedes: int | None,
    snapshot_id: int | None = None,
) -> ReviewResolution:
    resolution = ReviewResolution(
        review_item_id=item.id,
        action=action,
        snapshot_id=snapshot_id,
        supersedes_resolution_id=supersedes,
    )
    db.add(resolution)
    # Flushed for its id, which every event it writes carries, and so a second current
    # resolution of the item fails here, before anything else is written.
    db.flush()
    return resolution


class _Links(TypedDict):
    """What every event a resolution writes carries, so undo reverses them together."""

    review_item_id: int
    review_resolution_id: int


def _links(item: ReviewItem, resolution: ReviewResolution) -> _Links:
    return {"review_item_id": item.id, "review_resolution_id": resolution.id}


def _resolve_snapshot(
    db: Session,
    item: ReviewItem,
    action: str,
    supersedes: int | None,
    stored: BalanceSnapshot | None,
) -> ReviewResolution:
    """`adjust` or `history`: store the snapshot; `adjust` also corrects history up to the next
    snapshot, leaving the current balance as it is. A re-decision reuses the snapshot the first
    resolution stored (snapshots are never deleted) instead of storing it again: `history` then
    writes nothing, and `adjust` computes its gap against the stored snapshot."""
    account = db.get_one(Account, item.account_id)
    if stored is None:
        held = HeldSnapshot.model_validate(item.request)
        fields = check_snapshot_fields(account, **held.model_dump())
        snapshot = BalanceSnapshot(account_id=account.id, **fields.model_dump())
        db.add(snapshot)
        # Flushed for its id, which the resolution and the snapshot's own adjust record.
        db.flush()
        resolution = _add_resolution(db, item, action, supersedes, snapshot.id)
    else:
        snapshot = stored
        # snapshot_id stays null: uq_review_resolutions_snapshot_id names the resolution that
        # stored it.
        resolution = _add_resolution(db, item, action, supersedes)

    gap = snapshot_gap(db, account, as_held(snapshot))
    if action != "adjust" or gap.gap == 0:
        return resolution
    check_gap(account, gap.gap, gap.ledger_points)
    if gap.next_snapshot is None:
        # Can't happen: it was held behind a later snapshot, and snapshots are never deleted.
        raise LedgerRuleError(
            f"Account {account.id} has no snapshot after balance_as_of to adjust up to."
        )
    adjust = _build_event(
        account,
        kind="adjust",
        points=gap.gap,
        occurred_at=snapshot.balance_as_of,
        source="reconciliation",
        # The snapshot's own adjust, the first time. A re-decision's can't claim it:
        # uq_ledger_events_snapshot_id allows one adjust per snapshot, and the first one, though
        # undone, still holds it. The snapshot list finds it through the resolution instead
        # (routes/balance_snapshots._adjust_for_snapshot), so adjust_reversed stays right.
        snapshot_id=snapshot.id if stored is None else None,
        **_links(item, resolution),
    )
    # The later snapshot's adjust was computed without this gap, so taking it back there keeps
    # that snapshot's balance, and the current one, as they are.
    later_adjust = _build_event(
        account,
        kind="adjust",
        points=-gap.gap,
        occurred_at=gap.next_snapshot.balance_as_of,
        source="reconciliation",
        **_links(item, resolution),
    )
    db.add_all([adjust, later_adjust])
    return resolution


def _resolve_event(
    db: Session, item: ReviewItem, action: str, supersedes: int | None
) -> ReviewResolution:
    """`missing`: record the event as asked. `already_counted`: also offset it at the snapshot
    that counted it, so only history before that snapshot changes."""
    account = db.get_one(Account, item.account_id)
    held = HeldEvent.model_validate(item.request)
    resolution = _add_resolution(db, item, action, supersedes)
    links = _links(item, resolution)
    event = _build_event(account, **held.model_dump(), **links)
    offsets = _build_offsets(db, links, [(account, held.points)], held, action)
    db.add_all([event, *offsets])
    return resolution


def _resolve_transfer(
    db: Session, item: ReviewItem, action: str, supersedes: int | None
) -> ReviewResolution:
    """As _resolve_event, for both legs. The source balance must still cover points_out unless
    the transfer already left it in a snapshot: always for `missing`, which spends the points
    now, and for `already_counted` when the source account has no snapshot at or after
    occurred_at (only the destination's snapshot counted it), since its out leg then gets no
    offset and does spend the points now. With a source offset the balance isn't checked: the
    offset puts the points back, so the current balance doesn't change."""
    if item.to_account_id is None:
        raise LedgerRuleError(f"Review item {item.id} has no to_account_id.")
    from_account = db.get_one(Account, item.account_id)
    to_account = db.get_one(Account, item.to_account_id)
    held = HeldTransfer.model_validate(item.request)
    resolution = _add_resolution(db, item, action, supersedes)
    links = _links(item, resolution)
    legs = [(from_account, -held.points_out), (to_account, held.points_in)]
    # Built first, since whether the source balance is checked depends on them.
    offsets = _build_offsets(db, links, legs, held, action)
    source_offset = any(offset.account_id == from_account.id for offset in offsets)
    transfer = _build_transfer(
        db,
        from_account,
        to_account,
        points_out=held.points_out,
        points_in=held.points_in,
        occurred_at=held.occurred_at,
        source=held.source,
        note=held.note,
        bonus_percent=held.bonus_percent,
        check_balance=not source_offset,
        **links,
    )
    db.add_all([transfer.out_leg, transfer.in_leg, *offsets])
    return resolution


def _build_offsets(
    db: Session,
    links: _Links,
    legs: list[tuple[Account, int]],
    held: HeldEvent | HeldTransfer,
    action: str,
) -> list[LedgerEvent]:
    """The `already_counted` adjusts, built (and so checked) but not added; none for `missing`."""
    if action != "already_counted":
        return []
    offsets = offsets_for(db, legs, held.occurred_at)
    if not offsets:
        # Can't happen: it was held behind a snapshot, and snapshots are never deleted.
        raise LedgerRuleError(
            "No snapshot is dated at or after occurred_at, so none has counted it; "
            "resolve it as missing."
        )
    return [
        _build_event(
            offset.account,
            kind="adjust",
            points=offset.points,
            occurred_at=offset.snapshot.balance_as_of,
            source="reconciliation",
            **links,
        )
        for offset in offsets
    ]
