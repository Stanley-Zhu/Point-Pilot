"""app.ledger's write path, record_event, record_transfer, record_snapshot and reverse_operation,
called directly."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.event import listen
from sqlalchemy.orm import Session

from app.ledger import (
    LedgerRuleError,
    RecordedTransfer,
    balance_at,
    expected_points_in,
    record_event,
    record_snapshot,
    record_transfer,
    reverse_operation,
    validate_transfer_ratio,
)
from app.models import Account, BalanceSnapshot, LedgerEvent, Program, TransferRatio
from app.review_queue import submit_event, submit_transfer

# After every opened_on the tests use, so funding an account never trips the date rule.
EARNED_AT = datetime(2026, 12, 5, tzinfo=UTC)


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


def test_reconciliation_event_without_a_snapshot_or_review_item_is_rejected(
    db: Session, account: Account
) -> None:
    assert_rejected(
        db,
        account,
        "snapshot_id or review_item_id must be set on reconciliation",
        kind="adjust",
        source="reconciliation",
    )


def test_snapshot_on_a_non_reconciliation_event_is_rejected(db: Session, account: Account) -> None:
    with pytest.raises(LedgerRuleError, match="snapshot_id must be set only on reconciliation"):
        record_event(
            db,
            account,
            kind="adjust",
            points=100,
            occurred_at=datetime(2026, 11, 1, tzinfo=UTC),
            source="manual",
            snapshot_id=1,
        )

    db.flush()
    assert event_count(db) == 0


def test_reconciliation_adjust_linked_to_a_review_item_is_accepted(
    db: Session, account: Account
) -> None:
    event = record_event(
        db,
        account,
        kind="adjust",
        points=-100,
        occurred_at=datetime(2026, 11, 1, tzinfo=UTC),
        source="reconciliation",
        review_item_id=1,
        review_resolution_id=2,
    )

    assert (event.snapshot_id, event.review_item_id, event.review_resolution_id) == (None, 1, 2)


@pytest.mark.parametrize(
    "links", [{"review_item_id": 1}, {"review_resolution_id": 2}], ids=["item", "resolution"]
)
def test_review_item_and_resolution_must_be_set_together(
    db: Session, account: Account, links: dict[str, int]
) -> None:
    with pytest.raises(LedgerRuleError, match="must be set together"):
        record_event(
            db,
            account,
            kind="earn",
            points=100,
            occurred_at=datetime(2026, 11, 1, tzinfo=UTC),
            source="manual",
            **links,
        )


def test_review_item_on_a_reversal_is_rejected(db: Session, account: Account) -> None:
    with pytest.raises(LedgerRuleError, match="review_item_id must not be set on reversal"):
        record_event(
            db,
            account,
            kind="reversal",
            points=-100,
            occurred_at=datetime(2026, 11, 1, tzinfo=UTC),
            source="manual",
            reverses_event_id=1,
            review_item_id=1,
            review_resolution_id=2,
        )


def test_reconciliation_event_that_is_not_an_adjust_is_rejected(
    db: Session, account: Account
) -> None:
    with pytest.raises(LedgerRuleError, match="reconciliation events must be adjust events"):
        record_event(
            db,
            account,
            kind="earn",
            points=100,
            occurred_at=datetime(2026, 11, 1, tzinfo=UTC),
            source="reconciliation",
            snapshot_id=1,
        )

    db.flush()
    assert event_count(db) == 0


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


@pytest.fixture
def other_account(db: Session, account: Account) -> Account:
    """A Chase account holding 10,000 points, with a 3:1 ratio from Chase to account's program."""
    program = Program(name="Chase Ultimate Rewards", kind="bank", currency_name="points")
    db.add(program)
    db.flush()
    chase = Account(program_id=program.id, opened_on=date(2020, 1, 1))
    db.add(chase)
    db.flush()
    db.add(
        TransferRatio(
            from_program_id=program.id, to_program_id=account.program_id, from_units=3, to_units=1
        )
    )
    record(db, chase, points=10_000, occurred_at=EARNED_AT)
    db.commit()
    return chase


def transfer(
    db: Session,
    from_account: Account,
    to_account: Account,
    *,
    # Any, so tests can pass amounts the int type would refuse.
    points_out: Any = 3_000,
    points_in: Any = 1_000,
    occurred_at: datetime = datetime(2026, 11, 1, tzinfo=UTC),
    bonus_percent: Any = 0,
) -> RecordedTransfer:
    """A valid 3:1 manual transfer; tests override only the fields they are checking."""
    return record_transfer(
        db,
        from_account,
        to_account,
        points_out=points_out,
        points_in=points_in,
        occurred_at=occurred_at,
        source="manual",
        note="Hyatt award",
        bonus_percent=bonus_percent,
    )


def assert_transfer_rejected(
    db: Session, from_account: Account, to_account: Account, match: str, **fields: Any
) -> None:
    """record_transfer raises LedgerRuleError and adds neither leg to the session."""
    before = event_count(db)

    with pytest.raises(LedgerRuleError, match=match):
        transfer(db, from_account, to_account, **fields)

    db.flush()
    assert event_count(db) == before


def test_record_transfer_adds_an_out_and_an_in_leg(
    db: Session, account: Account, other_account: Account
) -> None:
    recorded = transfer(db, other_account, account)

    db.flush()

    assert [(e.account_id, e.kind, e.points) for e in (recorded.out_leg, recorded.in_leg)] == [
        (other_account.id, "transfer_out", -3_000),
        (account.id, "transfer_in", 1_000),
    ]


def test_record_transfer_legs_share_the_group_time_source_and_note(
    db: Session, account: Account, other_account: Account
) -> None:
    recorded = transfer(db, other_account, account)

    db.flush()

    legs = (recorded.out_leg, recorded.in_leg)
    assert {(e.transfer_group_id, e.occurred_at, e.source, e.note) for e in legs} == {
        (recorded.transfer_group_id, datetime(2026, 11, 1, tzinfo=UTC), "manual", "Hyatt award")
    }


def test_record_transfer_does_not_commit(
    db: Session, account: Account, other_account: Account
) -> None:
    before = event_count(db)
    transfer(db, other_account, account)

    db.rollback()

    assert event_count(db) == before


def test_record_transfer_to_the_same_account_is_rejected(db: Session, account: Account) -> None:
    assert_transfer_rejected(db, account, account, "must be a different account")


@pytest.mark.parametrize("field", ["points_out", "points_in"])
@pytest.mark.parametrize("points", [0, -1_000, 10**12 + 1])
def test_record_transfer_amount_outside_1_to_the_cap_is_rejected(
    db: Session, account: Account, other_account: Account, field: str, points: int
) -> None:
    assert_transfer_rejected(
        db, other_account, account, f"{field} must be between 1 and", **{field: points}
    )


@pytest.mark.parametrize("field", ["points_out", "points_in"])
@pytest.mark.parametrize("value", [True, 1.5, "500", None])
def test_record_transfer_amount_of_the_wrong_type_is_rejected(
    db: Session, account: Account, other_account: Account, field: str, value: Any
) -> None:
    assert_transfer_rejected(
        db, other_account, account, f"{field}: Input should be a valid integer", **{field: value}
    )


@pytest.mark.parametrize("opened_late", ["from", "to"])
def test_record_transfer_before_either_accounts_opened_on_adds_neither_leg(
    db: Session, account: Account, other_account: Account, opened_late: str
) -> None:
    # With opened_late "to", the in leg fails after the out leg is built.
    late = other_account if opened_late == "from" else account
    late.opened_on = date(2026, 12, 1)

    assert_transfer_rejected(db, other_account, account, f"account {late.id}'s opened_on")


def test_record_transfer_occurred_at_without_a_time_zone_is_rejected(
    db: Session, account: Account, other_account: Account
) -> None:
    assert_transfer_rejected(
        db,
        other_account,
        account,
        "occurred_at must include a time zone",
        occurred_at=datetime(2026, 11, 1),
    )



def test_record_transfer_whose_in_leg_fails_never_adds_the_out_leg(
    db: Session, account: Account, other_account: Account
) -> None:
    account.opened_on = date(2026, 12, 1)
    db.flush()
    added: list[object] = []

    # Added at all, not just flushed: any flush before the error (an autoflush, say) would
    # write a pending out leg that removing it from the session afterwards can't take back.
    def track(_session: Session, obj: object) -> None:
        added.append(obj)

    listen(db, "transient_to_pending", track)

    with pytest.raises(LedgerRuleError, match=f"account {account.id}'s opened_on"):
        transfer(db, other_account, account)

    assert added == []


def test_reverse_operation_whose_later_reversal_fails_adds_none(
    db: Session, account: Account, other_account: Account
) -> None:
    # An in leg past the points cap, which only a direct insert can write, fails its reversal
    # after the out leg's reversal is built.
    group = uuid.uuid4()
    fields: dict[str, Any] = {
        "occurred_at": datetime(2026, 11, 1, tzinfo=UTC),
        "source": "manual",
        "transfer_group_id": group,
    }
    out_leg = LedgerEvent(account_id=other_account.id, kind="transfer_out", points=-100, **fields)
    in_leg = LedgerEvent(account_id=account.id, kind="transfer_in", points=2 * 10**12, **fields)
    db.add_all([out_leg, in_leg])
    db.flush()
    added: list[object] = []

    # Added at all, not just flushed: a pending reversal would be written by the next flush.
    def track(_session: Session, obj: object) -> None:
        added.append(obj)

    listen(db, "transient_to_pending", track)

    with pytest.raises(LedgerRuleError, match="points must be between"):
        reverse_operation(db, out_leg)

    assert added == []


def set_ratio(db: Session, from_units: int, to_units: int) -> None:
    """Changes the fixtures' Chase-to-Hyatt ratio."""
    ratio = db.scalars(select(TransferRatio)).one()
    ratio.from_units, ratio.to_units = from_units, to_units
    db.flush()


def test_record_transfer_with_a_bonus_adds_it_to_points_in(
    db: Session, account: Account, other_account: Account
) -> None:
    set_ratio(db, 1, 1)

    recorded = transfer(
        db, other_account, account, points_out=1_000, points_in=1_300, bonus_percent=30
    )

    assert (recorded.out_leg.points, recorded.in_leg.points) == (-1_000, 1_300)


def test_record_transfer_rounds_points_in_down(
    db: Session, account: Account, other_account: Account
) -> None:
    # 1,000 at 3:1 with +25% is 416.67.
    recorded = transfer(
        db, other_account, account, points_out=1_000, points_in=416, bonus_percent=25
    )

    assert recorded.in_leg.points == 416


@pytest.mark.parametrize("points_in", [999, 1_001])
def test_record_transfer_points_in_off_the_ratio_is_rejected(
    db: Session, account: Account, other_account: Account, points_in: int
) -> None:
    assert_transfer_rejected(
        db,
        other_account,
        account,
        "points_in must be 1000 for 3000 points_out at 3:1 with a 0% bonus",
        points_in=points_in,
    )


@pytest.mark.parametrize("bonus_percent", [-1, 1_001])
def test_record_transfer_bonus_outside_0_to_1000_is_rejected(
    db: Session, account: Account, other_account: Account, bonus_percent: int
) -> None:
    assert_transfer_rejected(
        db,
        other_account,
        account,
        "bonus_percent must be between 0 and 1000",
        bonus_percent=bonus_percent,
    )


def test_record_transfer_bonus_of_the_wrong_type_is_rejected(
    db: Session, account: Account, other_account: Account
) -> None:
    assert_transfer_rejected(
        db,
        other_account,
        account,
        "bonus_percent: Input should be a valid integer",
        bonus_percent="30",
    )


def test_record_transfer_without_a_ratio_is_rejected(
    db: Session, account: Account, other_account: Account
) -> None:
    # The fixtures' ratio is Chase to Hyatt only.
    record(db, account, points=10_000, occurred_at=EARNED_AT)

    assert_transfer_rejected(
        db,
        account,
        other_account,
        f"No transfer ratio from program {account.program_id} "
        f"to program {other_account.program_id}",
        points_out=1_000,
        points_in=1_000,
    )


@pytest.mark.parametrize("closed_side", ["from_account_id", "to_account_id"])
def test_record_transfer_with_a_closed_account_is_rejected(
    db: Session, account: Account, other_account: Account, closed_side: str
) -> None:
    closed = other_account if closed_side == "from_account_id" else account
    closed.status = "closed"
    db.flush()

    assert_transfer_rejected(
        db,
        other_account,
        account,
        f"{closed_side} must be an active account; account {closed.id} is closed",
    )


def test_record_transfer_within_one_program_is_rejected(
    db: Session, account: Account, other_account: Account
) -> None:
    other_account.status = "closed"
    rejoined = Account(program_id=other_account.program_id, opened_on=date(2020, 1, 1))
    db.add(rejoined)
    db.flush()

    assert_transfer_rejected(
        db, other_account, rejoined, "to_account_id must be on a different program"
    )


def test_record_transfer_of_the_whole_balance_is_allowed(
    db: Session, account: Account, other_account: Account
) -> None:
    recorded = transfer(db, other_account, account, points_out=10_000, points_in=3_333)

    assert recorded.out_leg.points == -10_000


def test_record_transfer_beyond_the_balance_is_rejected(
    db: Session, account: Account, other_account: Account
) -> None:
    assert_transfer_rejected(
        db,
        other_account,
        account,
        f"points_out must not exceed account {other_account.id}'s balance, 10000",
        points_out=10_002,
        points_in=3_334,
    )


def test_record_transfer_counts_pending_events_in_the_balance(
    db: Session, account: Account, other_account: Account
) -> None:
    # A bulk writer's earlier, uncommitted burn is flushed before the balance is read.
    record(db, other_account, kind="burn", points=-9_000)

    assert_transfer_rejected(
        db, other_account, account, "balance, 1000", points_out=3_000, points_in=1_000
    )


def test_record_transfer_locks_the_source_account_before_reading_its_balance(
    db: Session, account: Account, other_account: Account
) -> None:
    statements: list[str] = []

    def capture(*args: Any) -> None:
        statements.append(str(args[2]))

    listen(db.connection(), "before_cursor_execute", capture)

    transfer(db, other_account, account)

    # NO KEY UPDATE, so event inserts' foreign key checks on the account don't wait for it.
    lock = next(i for i, sql in enumerate(statements) if "FOR NO KEY UPDATE" in sql)
    balance = next(i for i, sql in enumerate(statements) if "account_balances" in sql)
    assert "FROM accounts" in statements[lock]
    assert lock < balance


def test_submit_transfer_locks_both_accounts_in_id_order_before_reading_snapshots(
    db: Session, account: Account, other_account: Account
) -> None:
    statements: list[str] = []
    params: list[Any] = []

    def capture(*args: Any) -> None:
        statements.append(str(args[2]))
        params.append(args[3])

    listen(db.connection(), "before_cursor_execute", capture)

    submit_transfer(
        db,
        other_account,
        account,
        points_out=3_000,
        points_in=1_000,
        occurred_at=datetime(2026, 12, 6, tzinfo=UTC),
        source="manual",
    )

    locks = [i for i, sql in enumerate(statements) if "FOR NO KEY UPDATE" in sql]
    snapshots = next(i for i, sql in enumerate(statements) if "FROM balance_snapshots" in sql)
    locked_ids = [next(iter(params[i].values())) for i in locks[:2]]
    assert locked_ids == sorted([account.id, other_account.id])
    assert locks[1] < snapshots


@pytest.mark.parametrize(
    ("from_units", "to_units", "message"),
    [
        (0, 1, "from_units must be between 1 and 1000000"),
        (1, -1, "to_units must be between 1 and 1000000"),
        (10**6 + 1, 1, "from_units must be between 1 and 1000000"),
    ],
)
def test_ratio_units_outside_1_to_the_cap_are_rejected(
    from_units: int, to_units: int, message: str
) -> None:
    with pytest.raises(LedgerRuleError, match=message):
        validate_transfer_ratio(1, 2, from_units, to_units)


def test_ratio_within_one_program_is_rejected() -> None:
    with pytest.raises(LedgerRuleError, match="to_program_id must be a different program"):
        validate_transfer_ratio(1, 1, 1, 1)


@pytest.mark.parametrize(
    ("points_out", "from_units", "to_units", "bonus_percent", "expected"),
    [
        (1_000, 1, 1, 0, 1_000),
        (1_000, 1, 2, 0, 2_000),
        (1_000, 3, 1, 0, 333),
        (1_000, 1, 1, 30, 1_300),
        (1_000, 3, 1, 25, 416),
        (10**12, 1, 10**6, 1_000, 11 * 10**18),
    ],
)
def test_expected_points_in_rounds_down_in_integers(
    points_out: int, from_units: int, to_units: int, bonus_percent: int, expected: int
) -> None:
    ratio = TransferRatio(from_units=from_units, to_units=to_units)

    assert expected_points_in(points_out, ratio, bonus_percent) == expected


def snapshot_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(BalanceSnapshot)) or 0


def snapshot(
    db: Session,
    account: Account,
    *,
    # Any, so tests can pass values the types would refuse.
    points: Any = 1_000,
    balance_as_of: Any = datetime(2026, 12, 10, tzinfo=UTC),
    source: Any = "manual",
    external_ref: Any = None,
) -> Any:
    """A valid manual snapshot dated after EARNED_AT; tests override only the fields they check."""
    return record_snapshot(
        db,
        account,
        points=points,
        balance_as_of=balance_as_of,
        source=source,
        external_ref=external_ref,
    )


def assert_snapshot_rejected(db: Session, account: Account, match: str, **fields: Any) -> None:
    """record_snapshot raises LedgerRuleError and adds neither a snapshot nor an event."""
    snapshots, events = snapshot_count(db), event_count(db)

    with pytest.raises(LedgerRuleError, match=match):
        snapshot(db, account, **fields)

    db.flush()
    assert (snapshot_count(db), event_count(db)) == (snapshots, events)


def test_record_snapshot_adds_the_snapshot_and_its_adjust(db: Session, account: Account) -> None:
    record(db, account, points=5_000, occurred_at=EARNED_AT)

    recorded = snapshot(db, account, points=4_000)

    db.flush()
    assert recorded.ledger_points == 5_000
    assert recorded.adjust is not None
    assert (recorded.adjust.kind, recorded.adjust.points, recorded.adjust.source) == (
        "adjust",
        -1_000,
        "reconciliation",
    )
    assert recorded.adjust.snapshot_id == recorded.snapshot.id
    assert recorded.adjust.occurred_at == recorded.snapshot.balance_as_of


def test_record_snapshot_in_step_adds_no_adjust(db: Session, account: Account) -> None:
    record(db, account, points=1_000, occurred_at=EARNED_AT)
    before = event_count(db)

    recorded = snapshot(db, account, points=1_000)

    assert recorded.adjust is None
    assert event_count(db) == before
    assert recorded.snapshot in db


def test_record_snapshot_does_not_commit(db: Session, account: Account) -> None:
    snapshot(db, account, points=1_000)

    db.rollback()

    assert (snapshot_count(db), event_count(db)) == (0, 0)


def test_record_snapshot_counts_pending_events_in_the_ledger_balance(
    db: Session, account: Account
) -> None:
    # A bulk writer's earlier, uncommitted earn is flushed before the balance is read.
    record(db, account, points=1_000, occurred_at=EARNED_AT)

    recorded = snapshot(db, account, points=1_000)

    assert recorded.adjust is None


def test_record_snapshot_locks_the_account_before_reading_its_balance(
    db: Session, account: Account
) -> None:
    statements: list[str] = []

    def capture(*args: Any) -> None:
        statements.append(str(args[2]))

    listen(db.connection(), "before_cursor_execute", capture)

    snapshot(db, account)

    lock = next(i for i, sql in enumerate(statements) if "FOR NO KEY UPDATE" in sql)
    balance = next(i for i, sql in enumerate(statements) if "sum(ledger_events.points)" in sql)
    assert "FROM accounts" in statements[lock]
    assert lock < balance


@pytest.mark.parametrize("points", [-1, 10**12 + 1])
def test_record_snapshot_points_outside_0_to_the_cap_are_rejected(
    db: Session, account: Account, points: int
) -> None:
    assert_snapshot_rejected(db, account, "points must be between 0 and", points=points)


def test_record_snapshot_gap_past_the_cap_is_rejected(db: Session, account: Account) -> None:
    # Two events at the cap, so the ledger is 2 * 10**12 and a snapshot of 0 is 2 * 10**12 off.
    record(db, account, points=10**12, occurred_at=EARNED_AT)
    record(db, account, points=10**12, occurred_at=EARNED_AT)
    db.flush()

    assert_snapshot_rejected(db, account, "by more than 1000000000000", points=0)


def test_record_snapshot_balance_as_of_without_a_time_zone_is_rejected(
    db: Session, account: Account
) -> None:
    assert_snapshot_rejected(
        db, account, "balance_as_of must include a time zone", balance_as_of=datetime(2026, 12, 1)
    )


def test_record_snapshot_balance_as_of_before_opened_on_is_rejected(
    db: Session, account: Account
) -> None:
    assert_snapshot_rejected(
        db,
        account,
        "balance_as_of must not be before account",
        balance_as_of=datetime(2019, 1, 1, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("points", True, "points: Input should be a valid integer"),
        ("points", "500", "points: Input should be a valid integer"),
        ("balance_as_of", "2026-12-01T00:00:00Z", "balance_as_of: Input should be a valid datetime"),
        ("source", "reconciliation", "source: Input should be 'manual' or 'email'"),
        ("external_ref", 42, "external_ref: Input should be a valid string"),
    ],
)
def test_record_snapshot_wrong_argument_types_are_rejected(
    db: Session, account: Account, field: str, value: Any, message: str
) -> None:
    assert_snapshot_rejected(db, account, message, **{field: value})


def test_record_snapshot_older_than_the_latest_is_rejected(db: Session, account: Account) -> None:
    snapshot(db, account, balance_as_of=datetime(2026, 12, 10, tzinfo=UTC))

    assert_snapshot_rejected(
        db,
        account,
        "balance_as_of must not be before .* latest snapshot",
        balance_as_of=datetime(2026, 12, 1, tzinfo=UTC),
    )


def test_balance_at_leaves_out_an_undone_event_and_its_reversal(
    db: Session, account: Account
) -> None:
    earn = record(db, account, points=100, occurred_at=datetime(2026, 11, 1, tzinfo=UTC))
    db.flush()
    reverse_operation(db, earn, now=datetime(2026, 12, 15, tzinfo=UTC))

    points = balance_at(db, account, datetime(2026, 12, 1, tzinfo=UTC))

    assert points == 0


def test_reverse_operation_of_a_reconciliation_adjust_reverses_only_it(
    db: Session, account: Account
) -> None:
    record(db, account, points=5_000, occurred_at=EARNED_AT)
    recorded = snapshot(db, account, points=4_000)
    db.flush()
    assert recorded.adjust is not None

    reversals = reverse_operation(db, recorded.adjust)

    assert [(r.reverses_event_id, r.points, r.snapshot_id) for r in reversals] == [
        (recorded.adjust.id, 1_000, None)
    ]


def test_submit_event_locks_the_account_before_reading_its_latest_snapshot(
    db: Session, account: Account
) -> None:
    statements: list[str] = []

    def capture(*args: Any) -> None:
        statements.append(str(args[2]))

    listen(db.connection(), "before_cursor_execute", capture)

    submit_event(db, account, kind="earn", points=100, occurred_at=EARNED_AT, source="manual")

    lock = next(i for i, sql in enumerate(statements) if "FOR NO KEY UPDATE" in sql)
    latest = next(i for i, sql in enumerate(statements) if "FROM balance_snapshots" in sql)
    assert "FROM accounts" in statements[lock]
    assert lock < latest
