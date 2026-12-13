"""app.ledger's write path, record_event and reverse_operation, called directly."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ledger import LedgerRuleError, record_event, reverse_operation
from app.models import Account, LedgerEvent, Program


@pytest.fixture
def account(db: Session) -> Account:
    program = Program(name="World of Hyatt", kind="hotel", currency_name="points")
    db.add(program)
    db.flush()
    account = Account(program_id=program.id, opened_on=date(2020, 1, 1))
    db.add(account)
    # Committed (to the test's savepoint), so a rollback in a test keeps the account.
    db.commit()
    return account


def event_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(LedgerEvent)) or 0


def record(
    db: Session,
    account: Account,
    *,
    kind: str = "earn",
    points: int = 100,
    occurred_at: datetime = datetime(2026, 11, 1, tzinfo=UTC),
    note: str | None = None,
) -> LedgerEvent:
    """A valid manual earn; tests override only the fields they are checking."""
    return record_event(
        db, account, kind=kind, points=points, occurred_at=occurred_at, source="manual", note=note
    )


def test_record_event_adds_the_event_to_the_session(db: Session, account: Account) -> None:
    event = record(db, account, note="Welcome bonus")

    db.flush()

    assert (event.account_id, event.kind, event.points, event.note) == (
        account.id, "earn", 100, "Welcome bonus"
    )


def test_record_event_does_not_commit(db: Session, account: Account) -> None:
    record(db, account)

    db.rollback()

    assert event_count(db) == 0


def test_record_event_rejects_occurred_at_before_opened_on(db: Session, account: Account) -> None:
    with pytest.raises(LedgerRuleError, match="opened_on"):
        record(db, account, occurred_at=datetime(2019, 12, 1, tzinfo=UTC))


@pytest.mark.parametrize("points", [10**12 + 1, -(10**12) - 1])
def test_record_event_rejects_points_past_the_cap(
    db: Session, account: Account, points: int
) -> None:
    with pytest.raises(LedgerRuleError, match="points"):
        record(db, account, kind="adjust", points=points)


def test_rejected_event_is_not_added(db: Session, account: Account) -> None:
    with pytest.raises(LedgerRuleError):
        record(db, account, occurred_at=datetime(2019, 12, 1, tzinfo=UTC))

    db.flush()

    assert event_count(db) == 0


def test_reversal_before_the_accounts_first_instant_is_dated_at_that_instant(
    db: Session, account: Account
) -> None:
    account.opened_on = date(2026, 6, 1)
    original = record(db, account, occurred_at=datetime(2026, 6, 1, tzinfo=UTC))
    db.flush()
    # An hour before 2026-06-01 begins in UTC+14 (2026-05-31T10:00Z), the account's first instant.
    now = datetime(2026, 5, 31, 9, tzinfo=UTC)

    [reversal] = reverse_operation(db, original, now=now)

    assert reversal.occurred_at == datetime(2026, 5, 31, 10, tzinfo=UTC)


def test_reversal_after_the_accounts_first_instant_is_dated_now(
    db: Session, account: Account
) -> None:
    account.opened_on = date(2026, 6, 1)
    original = record(db, account, occurred_at=datetime(2026, 6, 1, tzinfo=UTC))
    db.flush()
    now = datetime(2026, 7, 1, 12, tzinfo=UTC)

    [reversal] = reverse_operation(db, original, now=now)

    assert reversal.occurred_at == now
