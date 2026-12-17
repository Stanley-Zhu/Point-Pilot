"""The ledger's write path and rules, shared by every writer: the API routes (events, transfers,
snapshots) now, and later CSV import and the email worker. Also the transfer-ratio rules
transfers rely on.

record_event() is the only way app code writes a ledger event, so no writer can skip a rule;
record_transfer() runs the same checks (_build_event) on both legs before adding either, and
record_snapshot() runs them on the reconciliation adjust it writes when a snapshot disagrees
with the ledger. app/review_queue.py, which holds writes dated behind a snapshot for review and
resolves them, builds its events with the same _build_event and _build_transfer.
Nothing here commits: callers commit, so several events form one transaction. Plain Python,
not HTTP: callers translate LedgerRuleError into their own error (a 422, a skipped row).
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.models import Account, BalanceSnapshot, LedgerEvent, TransferRatio
from app.models.views import account_balances

# Mirrors ck_ledger_events_kind.
LedgerEventKind = Literal[
    "earn", "burn", "transfer_in", "transfer_out", "expire", "adjust", "reversal"
]
# Mirrors ck_ledger_events_source.
LedgerEventSource = Literal["manual", "csv", "email", "reconciliation"]
# Mirrors ck_balance_snapshots_source.
SnapshotSource = Literal["manual", "email"]

TRANSFER_KINDS = ("transfer_in", "transfer_out")
# Mirrors ck_ledger_events_sign_matches_kind.
POSITIVE_KINDS = ("earn", "transfer_in")
NEGATIVE_KINDS = ("burn", "transfer_out", "expire")

# Far below BIGINT, so the account_balances SUM can't overflow, and below 2**53, so JS numbers stay exact.
# Symmetric, so negating any accepted value (a reversal) stays in range.
MAX_POINTS = 10**12
# A day of slack for clock skew and time zones; the ledger records what has already happened.
FUTURE_SLACK = timedelta(days=1)
# No loyalty program predates it. Also keeps far years Postgres stores but psycopg can't read
# back (such as year 1 BC or 10000 UTC) out of the database.
EARLIEST_OCCURRED_AT = datetime(1970, 1, 1, tzinfo=UTC)
# UTC+14 is the earliest time zone, so its midnight is the first instant any date can begin.
EARLIEST_ZONE_OFFSET = timedelta(hours=14)
# Real ratios are small numbers (1:1, 3:1, 5:4); the cap keeps units well inside BIGINT.
MAX_RATIO_UNITS = 10**6
# A transfer bonus of up to +1000%; real ones are rarely above +100%.
MAX_BONUS_PERCENT = 1000


class LedgerRuleError(ValueError):
    """An event breaks a ledger rule. The message names the field and is safe to show the user."""


class LedgerEventFields(BaseModel):
    """The values record_event stores, checked for type. Internal, not an API shape.

    Strict, so nothing is coerced: callers such as CSV import may pass unparsed values, a bool
    would pass as an int, and the database would silently round a float into the ledger.
    """

    model_config = ConfigDict(strict=True, frozen=True)

    kind: LedgerEventKind
    points: int
    # Its time zone is checked by validate_occurred_at, with the other date rules.
    occurred_at: datetime
    source: LedgerEventSource
    note: str | None
    external_ref: str | None
    transfer_group_id: uuid.UUID | None
    reverses_event_id: int | None
    snapshot_id: int | None
    review_item_id: int | None
    review_resolution_id: int | None


def latest_occurred_at() -> datetime:
    return datetime.now(UTC) + FUTURE_SLACK


def today_utc() -> date:
    return datetime.now(UTC).date()


def latest_opened_on() -> date:
    """The same clock as latest_occurred_at, so an account can always hold an event dated now."""
    return latest_occurred_at().date()


def earliest_occurred_at(opened_on: date) -> datetime:
    return datetime.combine(opened_on, time.min, tzinfo=UTC) - EARLIEST_ZONE_OFFSET


def validate_occurred_at(
    account: Account, occurred_at: datetime, field: str = "occurred_at"
) -> None:
    """occurred_at must fall between the account's opened_on and now + 1 day.

    `field` names the value in the error, since a snapshot's balance_as_of follows the same rule.
    """
    # Checked first: comparing a naive datetime with an aware one raises TypeError.
    if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
        raise LedgerRuleError(f"{field} must include a time zone.")
    # opened_on has no time zone, so it counts from the start of that day in UTC+14, the earliest.
    if occurred_at < earliest_occurred_at(account.opened_on):
        raise LedgerRuleError(
            f"{field} must not be before account {account.id}'s opened_on, "
            f"{account.opened_on.isoformat()}."
        )
    if occurred_at > latest_occurred_at():
        raise LedgerRuleError(f"{field} must not be more than a day in the future.")


def record_event(
    db: Session,
    account: Account,
    *,
    kind: LedgerEventKind,
    points: int,
    occurred_at: datetime,
    source: LedgerEventSource,
    note: str | None = None,
    external_ref: str | None = None,
    transfer_group_id: uuid.UUID | None = None,
    reverses_event_id: int | None = None,
    snapshot_id: int | None = None,
    review_item_id: int | None = None,
    review_resolution_id: int | None = None,
) -> LedgerEvent:
    """Check every ledger rule, then add one event to the session. The caller commits.

    A broken rule raises LedgerRuleError before anything is added, so a writer that commits
    many events at once learns which one is bad.
    """
    event = _build_event(
        account,
        kind=kind,
        points=points,
        occurred_at=occurred_at,
        source=source,
        note=note,
        external_ref=external_ref,
        transfer_group_id=transfer_group_id,
        reverses_event_id=reverses_event_id,
        snapshot_id=snapshot_id,
        review_item_id=review_item_id,
        review_resolution_id=review_resolution_id,
    )
    db.add(event)
    return event


def _build_event(
    account: Account,
    *,
    kind: LedgerEventKind,
    points: int,
    occurred_at: datetime,
    source: LedgerEventSource,
    note: str | None = None,
    external_ref: str | None = None,
    transfer_group_id: uuid.UUID | None = None,
    reverses_event_id: int | None = None,
    snapshot_id: int | None = None,
    review_item_id: int | None = None,
    review_resolution_id: int | None = None,
) -> LedgerEvent:
    """record_event's checks and the event they allow, not yet in any session.

    Takes no session, so it can't add or flush anything; a multi-event operation builds every
    event first, then adds them all, and a broken rule leaves nothing behind.
    """
    try:
        fields = LedgerEventFields(
            kind=kind,
            points=points,
            occurred_at=occurred_at,
            source=source,
            note=note,
            external_ref=external_ref,
            transfer_group_id=transfer_group_id,
            reverses_event_id=reverses_event_id,
            snapshot_id=snapshot_id,
            review_item_id=review_item_id,
            review_resolution_id=review_resolution_id,
        )
    except ValidationError as exc:
        raise LedgerRuleError(_describe(exc)) from exc
    _check_points(fields.kind, fields.points)
    _check_links(
        fields.kind,
        fields.source,
        fields.transfer_group_id,
        fields.reverses_event_id,
        fields.snapshot_id,
        fields.review_item_id,
        fields.review_resolution_id,
    )
    validate_occurred_at(account, fields.occurred_at)
    # No relationships on LedgerEvent, so nothing can cascade it into a session.
    return LedgerEvent(account_id=account.id, **fields.model_dump())


class TransferAmounts(BaseModel):
    """record_transfer's amounts, checked for type before they are used. Internal."""

    # Strict for the same reasons as LedgerEventFields; also, -True and -"5" must not slip through.
    model_config = ConfigDict(strict=True, frozen=True)

    points_out: int
    points_in: int
    bonus_percent: int


def validate_transfer_ratio(
    from_program_id: int, to_program_id: int, from_units: int, to_units: int
) -> None:
    """A ratio links two different programs, with positive units on both sides."""
    if from_program_id == to_program_id:
        raise LedgerRuleError("to_program_id must be a different program from from_program_id.")
    for name, units in (("from_units", from_units), ("to_units", to_units)):
        if not 1 <= units <= MAX_RATIO_UNITS:
            raise LedgerRuleError(f"{name} must be between 1 and {MAX_RATIO_UNITS}.")


def expected_points_in(points_out: int, ratio: TransferRatio, bonus_percent: int) -> int:
    # Rounded down, in integers only: programs don't award fractions of a point.
    return (points_out * ratio.to_units * (100 + bonus_percent)) // (ratio.from_units * 100)


def balance_of(db: Session, account: Account) -> int:
    return db.scalar(
        select(account_balances.c.points).where(account_balances.c.account_id == account.id)
    ) or 0


class RecordedTransfer(NamedTuple):
    """record_transfer's result. The group id stays readable after a commit expires the legs."""

    transfer_group_id: uuid.UUID
    out_leg: LedgerEvent
    in_leg: LedgerEvent


def record_transfer(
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
) -> RecordedTransfer:
    """Add a transfer's two legs, out then in, sharing a new transfer_group_id. The caller commits.

    Amounts are positive; the out leg is negated here. Both accounts must be active and on
    different programs, the pair needs a transfer ratio, points_in must be exactly what that
    ratio (plus bonus_percent) gives for points_out, and the source balance must cover
    points_out. Raises LedgerRuleError with nothing added if any rule is broken.
    """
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
    db.add_all([transfer.out_leg, transfer.in_leg])
    return transfer


def _build_transfer(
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
    check_balance: bool = True,
    review_item_id: int | None = None,
    review_resolution_id: int | None = None,
) -> RecordedTransfer:
    """record_transfer's checks and the two legs they allow, not yet added to the session.

    Locks the source account (until the caller commits) for the balance check. check_balance
    is False only for a transfer the source balance already reflects (a review item resolved as
    already counted), which spends nothing now. review_item_id and review_resolution_id link
    both legs to the resolution that wrote them.
    """
    try:
        amounts = TransferAmounts(
            points_out=points_out, points_in=points_in, bonus_percent=bonus_percent
        )
    except ValidationError as exc:
        raise LedgerRuleError(_describe(exc)) from exc
    if from_account.id == to_account.id:
        raise LedgerRuleError("to_account_id must be a different account from from_account_id.")
    # Checked here, not left to the event checks, so the message names the amount that is wrong.
    for name, amount in (("points_out", amounts.points_out), ("points_in", amounts.points_in)):
        if not 0 < amount <= MAX_POINTS:
            raise LedgerRuleError(f"{name} must be between 1 and {MAX_POINTS}.")
    if not 0 <= amounts.bonus_percent <= MAX_BONUS_PERCENT:
        raise LedgerRuleError(f"bonus_percent must be between 0 and {MAX_BONUS_PERCENT}.")
    # Before the status check: only one account per program can be open, so two on the same
    # program means one is closed, and moving points within a program is the clearer mistake.
    if from_account.program_id == to_account.program_id:
        raise LedgerRuleError(
            "to_account_id must be on a different program from from_account_id."
        )
    for name, account in (("from_account_id", from_account), ("to_account_id", to_account)):
        if account.status != "active":
            raise LedgerRuleError(
                f"{name} must be an active account; account {account.id} is {account.status}."
            )
    ratio = db.scalar(
        select(TransferRatio).where(
            TransferRatio.from_program_id == from_account.program_id,
            TransferRatio.to_program_id == to_account.program_id,
        )
    )
    if ratio is None:
        raise LedgerRuleError(
            f"No transfer ratio from program {from_account.program_id} "
            f"to program {to_account.program_id}."
        )
    expected = expected_points_in(amounts.points_out, ratio, amounts.bonus_percent)
    if amounts.points_in != expected:
        raise LedgerRuleError(
            f"points_in must be {expected} for {amounts.points_out} points_out at "
            f"{ratio.from_units}:{ratio.to_units} with a {amounts.bonus_percent}% bonus."
        )

    group = uuid.uuid4()
    # Both legs are built, and so checked, before either is added: a failing in leg leaves
    # nothing in the session for a later flush or commit to write.
    out_leg = _build_event(
        from_account,
        kind="transfer_out",
        points=-amounts.points_out,
        occurred_at=occurred_at,
        source=source,
        note=note,
        transfer_group_id=group,
        review_item_id=review_item_id,
        review_resolution_id=review_resolution_id,
    )
    in_leg = _build_event(
        to_account,
        kind="transfer_in",
        points=amounts.points_in,
        occurred_at=occurred_at,
        source=source,
        note=note,
        transfer_group_id=group,
        review_item_id=review_item_id,
        review_resolution_id=review_resolution_id,
    )
    # Locked until the caller commits, so two transfers at once can't both spend one balance.
    _lock_account(db, from_account)
    if check_balance:
        balance = balance_of(db, from_account)
        if balance < amounts.points_out:
            raise LedgerRuleError(
                f"points_out must not exceed account {from_account.id}'s balance, {balance}."
            )
    return RecordedTransfer(group, out_leg, in_leg)


def _lock_account(db: Session, account: Account) -> None:
    """Lock the account's row until the caller commits, before reading a balance to act on.

    Transfers, snapshots, manual events and review resolutions take it, so two of them on one
    account run one after the other. NO KEY UPDATE, not UPDATE: the KEY SHARE that event
    inserts' foreign key checks take on accounts doesn't wait for it, so opposite transfers
    don't deadlock. Taking it again in the same transaction is a no-op.
    """
    lock = select(Account.id).where(Account.id == account.id)
    db.execute(lock.with_for_update(key_share=True))


def lock_accounts(db: Session, *accounts: Account) -> None:
    """_lock_account for several accounts, always in id order, so two writers that both need
    the same two accounts (opposite transfers, say) can't each hold one and wait for the other."""
    for account_id in sorted({account.id for account in accounts}):
        lock = select(Account.id).where(Account.id == account_id)
        db.execute(lock.with_for_update(key_share=True))


def latest_snapshot(db: Session, account: Account) -> BalanceSnapshot | None:
    """The account's snapshot with the latest balance_as_of (the newest id among ties), or None.

    Read it under the account's lock before acting on it, so a newer one can't be committed in
    between.
    """
    return db.scalar(
        select(BalanceSnapshot)
        .where(BalanceSnapshot.account_id == account.id)
        .order_by(BalanceSnapshot.balance_as_of.desc(), BalanceSnapshot.id.desc())
        .limit(1)
    )


class SnapshotFields(BaseModel):
    """record_snapshot's values, checked for type before they are used. Internal."""

    # Strict for the same reasons as LedgerEventFields.
    model_config = ConfigDict(strict=True, frozen=True)

    points: int
    # Its time zone is checked by validate_occurred_at, with the other date rules.
    balance_as_of: datetime
    source: SnapshotSource
    external_ref: str | None


class RecordedSnapshot(NamedTuple):
    """record_snapshot's result: the snapshot, the ledger balance it was compared with, and the
    reconciliation adjust that closed the gap, or None when the two already agreed."""

    snapshot: BalanceSnapshot
    ledger_points: int
    adjust: LedgerEvent | None


def check_snapshot_fields(
    account: Account,
    *,
    points: int,
    balance_as_of: datetime,
    source: SnapshotSource,
    external_ref: str | None,
) -> SnapshotFields:
    """A snapshot's own rules, before anything is locked or read: types, points, the date."""
    try:
        fields = SnapshotFields(
            points=points, balance_as_of=balance_as_of, source=source, external_ref=external_ref
        )
    except ValidationError as exc:
        raise LedgerRuleError(_describe(exc)) from exc
    # A program never reports a negative balance (ck_balance_snapshots_points_not_negative).
    if not 0 <= fields.points <= MAX_POINTS:
        raise LedgerRuleError(f"points must be between 0 and {MAX_POINTS}.")
    validate_occurred_at(account, fields.balance_as_of, "balance_as_of")
    return fields


def check_gap(account: Account, gap: int, ledger_points: int) -> None:
    """A snapshot's gap with the ledger must fit in one adjust's points."""
    if abs(gap) > MAX_POINTS:
        raise LedgerRuleError(
            f"points differs from account {account.id}'s ledger balance as of balance_as_of, "
            f"{ledger_points}, by more than {MAX_POINTS}."
        )


def balance_at(db: Session, account: Account, as_of: datetime) -> int:
    """The account's ledger balance at as_of: every event that occurred at or before it, except
    undone ones.

    An undone event and its reversal are both left out, so the event counts as never having
    happened at any as_of. Counting them by occurred_at instead would be wrong: a reversal is
    dated when it was made, so a backdated snapshot would count the undone event but not its
    reversal, and reconcile against points that were never there.
    Pending events in the session are flushed first (autoflush), so a bulk writer's earlier,
    uncommitted events count.
    """
    # Aliased, so SQLAlchemy doesn't correlate the subquery with the outer ledger_events.
    reversal = aliased(LedgerEvent)
    undone_ids = select(reversal.reverses_event_id).where(
        reversal.account_id == account.id, reversal.reverses_event_id.is_not(None)
    )
    total = db.scalar(
        select(func.coalesce(func.sum(LedgerEvent.points), 0)).where(
            LedgerEvent.account_id == account.id,
            LedgerEvent.occurred_at <= as_of,
            # Every reversal undoes an event, so this leaves out every reversal.
            LedgerEvent.reverses_event_id.is_(None),
            LedgerEvent.id.not_in(undone_ids),
        )
    )
    # SUM of BIGINT is NUMERIC, which psycopg reads as a Decimal.
    return int(total or 0)


def record_snapshot(
    db: Session,
    account: Account,
    *,
    points: int,
    balance_as_of: datetime,
    source: SnapshotSource,
    external_ref: str | None = None,
) -> RecordedSnapshot:
    """Add the balance a program reported, and reconcile the ledger with it. The caller commits.

    The snapshot is compared with the ledger balance as of balance_as_of (events that occurred
    at or before it, leaving out undone events and their reversals). If they differ, one adjust
    event with source 'reconciliation', dated balance_as_of and linked by snapshot_id, closes the
    gap, so the ledger agrees with the program from then on. Recording an identical snapshot
    again still adds a second snapshot row, but writes no second adjust as long as no event has
    since landed at or before balance_as_of (one that has is a new gap, and is adjusted).

    balance_as_of must not be earlier than the account's latest snapshot's (equal is allowed):
    an older snapshot's adjust would be dated before the newer one's, and the newer adjust,
    computed without it, would still stand, so the gap would be counted twice.

    balance_as_of follows an event's occurred_at rule, since it dates the adjust. Closed accounts
    are allowed, like manual events: a closing statement can still correct the ledger. Raises
    LedgerRuleError with nothing added if any rule is broken.
    """
    fields = check_snapshot_fields(
        account,
        points=points,
        balance_as_of=balance_as_of,
        source=source,
        external_ref=external_ref,
    )

    # Locked before the balance is read, so two snapshots at once can't both see the same gap and
    # adjust it twice, and a transfer can't spend points the adjust is about to take away.
    _lock_account(db, account)
    # Read under the lock, so a newer snapshot can't be committed between this check and the adjust.
    latest = latest_snapshot(db, account)
    if latest is not None and fields.balance_as_of < latest.balance_as_of:
        raise LedgerRuleError(
            f"balance_as_of must not be before account {account.id}'s latest snapshot, "
            f"as of {latest.balance_as_of.isoformat()}."
        )
    ledger_points = balance_at(db, account, fields.balance_as_of)
    gap = fields.points - ledger_points
    # Checked before the snapshot is added, with every other rule the adjust could break (its
    # kind, source, links and date are fixed or checked above), so _build_event can't fail
    # after the snapshot is flushed and leave it behind without its adjust.
    check_gap(account, gap, ledger_points)

    snapshot = BalanceSnapshot(account_id=account.id, **fields.model_dump())
    db.add(snapshot)
    if gap == 0:
        return RecordedSnapshot(snapshot, ledger_points, None)
    # Flushed for its id, which the adjust records as snapshot_id.
    db.flush()
    adjust = _build_event(
        account,
        kind="adjust",
        points=gap,
        occurred_at=fields.balance_as_of,
        source="reconciliation",
        snapshot_id=snapshot.id,
    )
    db.add(adjust)
    return RecordedSnapshot(snapshot, ledger_points, adjust)


def _describe(exc: ValidationError) -> str:
    """Every bad field in one message, such as "points: Input should be a valid integer"."""
    return "; ".join(f"{error['loc'][0]}: {error['msg']}" for error in exc.errors()) + "."


def _check_points(kind: str, points: int) -> None:
    if kind in POSITIVE_KINDS and points <= 0:
        raise LedgerRuleError(f"points must be positive for {kind} events.")
    if kind in NEGATIVE_KINDS and points >= 0:
        raise LedgerRuleError(f"points must be negative for {kind} events.")
    if points == 0:
        raise LedgerRuleError(f"points must not be 0 for {kind} events.")
    if abs(points) > MAX_POINTS:
        raise LedgerRuleError(f"points must be between -{MAX_POINTS} and {MAX_POINTS}.")


def _check_links(
    kind: str,
    source: str,
    transfer_group_id: uuid.UUID | None,
    reverses_event_id: int | None,
    snapshot_id: int | None,
    review_item_id: int | None,
    review_resolution_id: int | None,
) -> None:
    # Mirrors ck_ledger_events_transfer_has_group, and also keeps other kinds (a reversal,
    # say) out of a transfer's group, which undo treats as one operation.
    if (kind in TRANSFER_KINDS) != (transfer_group_id is not None):
        raise LedgerRuleError(
            "transfer_group_id must be set on transfer_in and transfer_out events, and only on them."
        )
    # Mirrors ck_ledger_events_reversal_has_target.
    if (kind == "reversal") != (reverses_event_id is not None):
        raise LedgerRuleError(
            "reverses_event_id must be set on reversal events, and only on them."
        )
    # A reconciliation event is an adjust that brings the ledger in line with what a program
    # reported, so it must say why: the snapshot whose gap it closes, or the review item whose
    # resolution corrected history (the snapshot list and undo rely on these links). Only
    # reconciliation events may claim a snapshot.
    if snapshot_id is not None and source != "reconciliation":
        raise LedgerRuleError("snapshot_id must be set only on reconciliation events.")
    if source == "reconciliation" and snapshot_id is None and review_item_id is None:
        raise LedgerRuleError(
            "snapshot_id or review_item_id must be set on reconciliation events."
        )
    if source == "reconciliation" and kind != "adjust":
        raise LedgerRuleError("reconciliation events must be adjust events.")
    # Mirrors fk_ledger_events_review_resolution_id_review_resolutions's MATCH FULL: an event
    # names the resolution that wrote it together with that resolution's item.
    if (review_item_id is None) != (review_resolution_id is None):
        raise LedgerRuleError("review_item_id and review_resolution_id must be set together.")
    # A reversal belongs to no operation of its own (it can't be undone), so it must not join
    # the resolution whose events it undoes.
    if kind == "reversal" and review_item_id is not None:
        raise LedgerRuleError("review_item_id must not be set on reversal events.")


def operation_of(db: Session, event: LedgerEvent) -> list[LedgerEvent]:
    """Every event written together with this one, which undo must reverse together."""
    # First, since a resolution can write a transfer's legs and the adjusts that offset them,
    # or a snapshot's adjust and the adjust that cancels it later on: all one operation. By the
    # resolution, not the item: an item decided again after an undo also has the earlier
    # resolution's events, which are already reversed and must be left alone.
    if event.review_resolution_id is not None:
        return list(
            db.scalars(
                select(LedgerEvent)
                .where(LedgerEvent.review_resolution_id == event.review_resolution_id)
                .order_by(LedgerEvent.id)
            )
        )
    if event.transfer_group_id is not None:
        return list(
            db.scalars(
                select(LedgerEvent)
                .where(LedgerEvent.transfer_group_id == event.transfer_group_id)
                .order_by(LedgerEvent.id)
            )
        )
    # A reconciliation adjust (snapshot_id set, no review item) is an operation of its own. Its
    # snapshot stays: it is a record of what the program reported, not a ledger event, so there
    # is nothing to reverse. Undoing the adjust leaves the ledger out of step with that snapshot again, until
    # the next snapshot reconciles it.
    return [event]


def reverse_operation(
    db: Session, event: LedgerEvent, now: datetime | None = None
) -> list[LedgerEvent]:
    """Add a reversal for every event in the event's operation. The caller commits.

    Every reversal is built, and so checked, before any is added, so a broken rule on a later
    one leaves nothing in the session. Doesn't check for earlier reversals: the UNIQUE on
    reverses_event_id fails the commit, which also catches two undos racing. `now` is the
    undo time; tests pass it to pin the clock.
    """
    if event.kind == "reversal":
        raise LedgerRuleError(
            f"Event {event.id} is a reversal; undoing a reversal is not supported."
        )
    now = now or datetime.now(UTC)
    reversals: list[LedgerEvent] = []
    for original in operation_of(db, event):
        account = db.get_one(Account, original.account_id)
        reversals.append(
            _build_event(
                account,
                kind="reversal",
                points=-original.points,
                # Undo is always allowed, so an account whose opened_on hasn't begun in any
                # time zone yet (it may be tomorrow in UTC) gets its first allowed instant.
                occurred_at=max(now, earliest_occurred_at(account.opened_on)),
                source="manual",
                reverses_event_id=original.id,
            )
        )
    db.add_all(reversals)
    return reversals
