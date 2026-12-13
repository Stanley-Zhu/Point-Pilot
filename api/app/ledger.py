"""The ledger's write path and rules, shared by every writer: the API routes now, and later
transfers, CSV import and the email worker.

record_event() is the only way app code writes a ledger event, so no writer can skip a rule.
Nothing here commits: callers commit, so several events form one transaction. Plain Python,
not HTTP: callers translate LedgerRuleError into their own error (a 422, a skipped row).
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal, get_args

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, LedgerEvent

# Mirrors ck_ledger_events_kind.
LedgerEventKind = Literal[
    "earn", "burn", "transfer_in", "transfer_out", "expire", "adjust", "reversal"
]
# Mirrors ck_ledger_events_source.
LedgerEventSource = Literal["manual", "csv", "email", "reconciliation"]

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


class LedgerRuleError(ValueError):
    """An event breaks a ledger rule. The message names the field and is safe to show the user."""


def latest_occurred_at() -> datetime:
    return datetime.now(UTC) + FUTURE_SLACK


def today_utc() -> date:
    return datetime.now(UTC).date()


def latest_opened_on() -> date:
    """The same clock as latest_occurred_at, so an account can always hold an event dated now."""
    return latest_occurred_at().date()


def earliest_occurred_at(opened_on: date) -> datetime:
    return datetime.combine(opened_on, time.min, tzinfo=UTC) - EARLIEST_ZONE_OFFSET


def validate_occurred_at(account: Account, occurred_at: datetime) -> None:
    """occurred_at must fall between the account's opened_on and now + 1 day."""
    # Checked first: comparing a naive datetime with an aware one raises TypeError.
    if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
        raise LedgerRuleError("occurred_at must include a time zone.")
    # opened_on has no time zone, so it counts from the start of that day in UTC+14, the earliest.
    if occurred_at < earliest_occurred_at(account.opened_on):
        raise LedgerRuleError(
            f"occurred_at must not be before account {account.id}'s opened_on, "
            f"{account.opened_on.isoformat()}."
        )
    if occurred_at > latest_occurred_at():
        raise LedgerRuleError("occurred_at must not be more than a day in the future.")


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
) -> LedgerEvent:
    """Check every ledger rule, then add one event to the session. The caller commits.

    A broken rule raises LedgerRuleError before anything is added, so a writer that commits
    many events at once learns which one is bad. The database CHECKs stay as a backstop.
    """
    _check_types(
        kind=kind,
        points=points,
        occurred_at=occurred_at,
        source=source,
        note=note,
        external_ref=external_ref,
        transfer_group_id=transfer_group_id,
        reverses_event_id=reverses_event_id,
        snapshot_id=snapshot_id,
    )
    _check_kind_and_source(kind, source)
    _check_points(kind, points)
    _check_links(kind, transfer_group_id, reverses_event_id)
    validate_occurred_at(account, occurred_at)
    event = LedgerEvent(
        account_id=account.id,
        kind=kind,
        points=points,
        occurred_at=occurred_at,
        source=source,
        note=note,
        external_ref=external_ref,
        transfer_group_id=transfer_group_id,
        reverses_event_id=reverses_event_id,
        snapshot_id=snapshot_id,
    )
    db.add(event)
    return event


# The type record_event expects for each argument it stores, and which may be None.
_FIELD_TYPES = {
    "kind": str,
    "points": int,
    "occurred_at": datetime,
    "source": str,
    "note": str,
    "external_ref": str,
    "transfer_group_id": uuid.UUID,
    "reverses_event_id": int,
    "snapshot_id": int,
}
_NULLABLE = {"note", "external_ref", "transfer_group_id", "reverses_event_id", "snapshot_id"}
_TYPE_NAMES = {str: "a string", int: "an integer", datetime: "a datetime", uuid.UUID: "a UUID"}


def _check_types(**fields: object) -> None:
    # Callers like CSV import may pass unparsed values: a bool passes as an int, and the
    # database would silently round a float into the append-only ledger.
    for name, value in fields.items():
        if value is None and name in _NULLABLE:
            continue
        expected = _FIELD_TYPES[name]
        # Exactly int, since bool is an int subclass; a date fails, since it isn't a datetime.
        ok = type(value) is int if expected is int else isinstance(value, expected)
        if not ok:
            raise LedgerRuleError(f"{name} must be {_TYPE_NAMES[expected]}.")


def _check_kind_and_source(kind: str, source: str) -> None:
    # Typed as Literals, but callers may pass unchecked strings (a CSV column, say).
    if kind not in get_args(LedgerEventKind):
        raise LedgerRuleError(f"kind {kind!r} is not a known kind.")
    if source not in get_args(LedgerEventSource):
        raise LedgerRuleError(f"source {source!r} is not a known source.")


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
    kind: str, transfer_group_id: uuid.UUID | None, reverses_event_id: int | None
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


def operation_of(db: Session, event: LedgerEvent) -> list[LedgerEvent]:
    """Every event written together with this one, which undo must reverse together."""
    if event.transfer_group_id is not None:
        return list(
            db.scalars(
                select(LedgerEvent)
                .where(LedgerEvent.transfer_group_id == event.transfer_group_id)
                .order_by(LedgerEvent.id)
            )
        )
    # Later: a reconciliation adjust and its snapshot (snapshot_id) form an operation too.
    return [event]


def reverse_operation(
    db: Session, event: LedgerEvent, now: datetime | None = None
) -> list[LedgerEvent]:
    """Add a reversal for every event in the event's operation. The caller commits.

    Doesn't check for earlier reversals: the UNIQUE on reverses_event_id fails the commit,
    which also catches two undos racing. `now` is the undo time; tests pass it to pin the clock.
    """
    if event.kind == "reversal":
        raise LedgerRuleError(
            f"Event {event.id} is a reversal; undoing a reversal is not supported."
        )
    now = now or datetime.now(UTC)
    reversals = []
    for original in operation_of(db, event):
        account = db.get_one(Account, original.account_id)
        reversals.append(
            record_event(
                db,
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
    return reversals
