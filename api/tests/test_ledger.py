"""app.ledger's write path, record_event and reverse_operation, called directly."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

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
    # Any, so tests can pass kinds and sources the Literal types would refuse.
    kind: Any = "earn",
    points: int = 100,
    occurred_at: datetime = datetime(2026, 11, 1, tzinfo=UTC),
    source: Any = "manual",
    note: str | None = None,
    transfer_group_id: uuid.UUID | None = None,
    reverses_event_id: int | None = None,
) -> LedgerEvent:
    """A valid manual earn; tests override only the fields they are checking."""
    return record_event(
        db,
        account,
        kind=kind,
        points=points,
        occurred_at=occurred_at,
        source=source,
        note=note,
        transfer_group_id=transfer_group_id,
        reverses_event_id=reverses_event_id,
    )


def assert_rejected(db: Session, account: Account, match: str, **fields: Any) -> None:
    """record_event raises LedgerRuleError and adds nothing to the session."""
    before = event_count(db)

    with pytest.raises(LedgerRuleError, match=match):
        record(db, account, **fields)

    db.flush()
    assert event_count(db) == before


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


def test_record_event_rejects_occurred_at_without_a_time_zone(
    db: Session, account: Account
) -> None:
    assert_rejected(
        db, account, "occurred_at must include a time zone", occurred_at=datetime(2026, 11, 1)
    )


def test_record_event_rejects_occurred_at_before_opened_on(db: Session, account: Account) -> None:
    assert_rejected(db, account, "opened_on", occurred_at=datetime(2019, 12, 1, tzinfo=UTC))


@pytest.mark.parametrize("points", [10**12 + 1, -(10**12) - 1])
def test_record_event_rejects_points_past_the_cap(
    db: Session, account: Account, points: int
) -> None:
    assert_rejected(db, account, "points must be between", kind="adjust", points=points)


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


@pytest.mark.parametrize(
    ("kind", "points", "linked"),
    [
        ("earn", 100, None),
        ("burn", -100, None),
        ("expire", -100, None),
        ("adjust", 100, None),
        ("adjust", -100, None),
        ("transfer_in", 100, "group"),
        ("transfer_out", -100, "group"),
        ("reversal", -100, "target"),
        ("reversal", 100, "target"),
    ],
)
def test_record_event_accepts_every_kind_with_its_rules_met(
    db: Session, account: Account, kind: str, points: int, linked: str | None
) -> None:
    target = record(db, account)
    db.flush()
    links: dict[str, Any] = {}
    if linked == "group":
        links["transfer_group_id"] = uuid.uuid4()
    if linked == "target":
        links["reverses_event_id"] = target.id

    record(db, account, kind=kind, points=points, **links)

    # The flush runs the database CHECKs too, so they agree with record_event.
    db.flush()
    assert event_count(db) == 2


def test_unknown_kind_is_rejected(db: Session, account: Account) -> None:
    assert_rejected(db, account, "kind: Input should be 'earn', 'burn'", kind="bonus")


def test_unknown_source_is_rejected(db: Session, account: Account) -> None:
    assert_rejected(db, account, "source: Input should be 'manual', 'csv'", source="fax")


@pytest.mark.parametrize(
    ("kind", "points", "message"),
    [
        ("earn", -100, "points must be positive for earn events"),
        ("transfer_in", -100, "points must be positive for transfer_in events"),
        ("burn", 100, "points must be negative for burn events"),
        ("expire", 100, "points must be negative for expire events"),
        ("transfer_out", 100, "points must be negative for transfer_out events"),
        ("earn", 0, "points must be positive for earn events"),
        ("adjust", 0, "points must not be 0 for adjust events"),
        ("reversal", 0, "points must not be 0 for reversal events"),
    ],
)
def test_points_with_the_wrong_sign_for_the_kind_are_rejected(
    db: Session, account: Account, kind: str, points: int, message: str
) -> None:
    # Links set as each kind needs, so only the sign is wrong.
    links: dict[str, Any] = {}
    if kind in ("transfer_in", "transfer_out"):
        links["transfer_group_id"] = uuid.uuid4()
    if kind == "reversal":
        links["reverses_event_id"] = 1

    assert_rejected(db, account, message, kind=kind, points=points, **links)


@pytest.mark.parametrize(("kind", "points"), [("transfer_in", 100), ("transfer_out", -100)])
def test_transfer_without_a_group_is_rejected(
    db: Session, account: Account, kind: str, points: int
) -> None:
    assert_rejected(db, account, "transfer_group_id must be set", kind=kind, points=points)


@pytest.mark.parametrize(
    ("kind", "points", "links"),
    [
        ("earn", 100, {}),
        # A reversal in a transfer's group would join that transfer's undo operation.
        ("reversal", -100, {"reverses_event_id": 1}),
    ],
)
def test_transfer_group_on_another_kind_is_rejected(
    db: Session, account: Account, kind: str, points: int, links: dict[str, Any]
) -> None:
    assert_rejected(
        db,
        account,
        "transfer_group_id must be set",
        kind=kind,
        points=points,
        transfer_group_id=uuid.uuid4(),
        **links,
    )


def test_reversal_without_a_target_is_rejected(db: Session, account: Account) -> None:
    assert_rejected(db, account, "reverses_event_id must be set", kind="reversal", points=-100)


def test_target_on_a_non_reversal_is_rejected(db: Session, account: Account) -> None:
    assert_rejected(db, account, "reverses_event_id must be set", reverses_event_id=1)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("points", True, "points: Input should be a valid integer"),
        ("points", 1.5, "points: Input should be a valid integer"),
        ("points", "500", "points: Input should be a valid integer"),
        ("occurred_at", "2026-11-01T00:00:00Z", "occurred_at: Input should be a valid datetime"),
        ("occurred_at", date(2026, 11, 1), "occurred_at: Input should be a valid datetime"),
        ("occurred_at", datetime(2026, 11, 1), "occurred_at must include a time zone"),
        ("kind", 1, "kind: Input should be 'earn'"),
        ("source", None, "source: Input should be 'manual'"),
        ("note", 42, "note: Input should be a valid string"),
        ("external_ref", 42, "external_ref: Input should be a valid string"),
        (
            "transfer_group_id",
            str(uuid.uuid4()),
            "transfer_group_id: Input should be an instance of UUID",
        ),
        ("reverses_event_id", "1", "reverses_event_id: Input should be a valid integer"),
        ("reverses_event_id", True, "reverses_event_id: Input should be a valid integer"),
        ("snapshot_id", 1.0, "snapshot_id: Input should be a valid integer"),
    ],
)
def test_wrong_argument_types_are_rejected(
    db: Session, account: Account, field: str, value: Any, message: str
) -> None:
    fields: dict[str, Any] = {
        "kind": "earn",
        "points": 100,
        "occurred_at": datetime(2026, 11, 1, tzinfo=UTC),
        "source": "manual",
        field: value,
    }

    with pytest.raises(LedgerRuleError, match=message):
        record_event(db, account, **fields)

    db.flush()
    assert event_count(db) == 0


def test_every_bad_field_is_named_in_one_error(db: Session, account: Account) -> None:
    fields: dict[str, Any] = {
        "kind": "earn",
        "points": "500",
        "occurred_at": "2026-11-01",
        "source": "fax",
    }

    with pytest.raises(LedgerRuleError) as exc_info:
        record_event(db, account, **fields)

    assert str(exc_info.value) == (
        "points: Input should be a valid integer; "
        "occurred_at: Input should be a valid datetime; "
        "source: Input should be 'manual', 'csv', 'email' or 'reconciliation'."
    )
