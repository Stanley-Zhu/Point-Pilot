"""The ledger tables and transfer ratios: constraints and grants, exercised as pointpilot_admin."""

import uuid
from datetime import UTC, date, datetime

import pytest
from psycopg import errors
from sqlalchemy import Executable, delete, text, update
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from app.models import (
    Account,
    BalanceSnapshot,
    LedgerEvent,
    Program,
    ReviewItem,
    ReviewResolution,
    TransferRatio,
)

OPENED_ON = date(2020, 1, 1)


@pytest.fixture
def account(db: Session) -> Account:
    program = Program(name="Chase Ultimate Rewards", kind="bank", currency_name="UR points")
    db.add(program)
    db.flush()
    account = Account(opened_on=OPENED_ON, program_id=program.id, member_ref="1234")
    db.add(account)
    db.flush()
    return account


def make_event(account: Account, **overrides: object) -> LedgerEvent:
    """A valid earn event; tests override only the fields they are checking."""
    fields: dict[str, object] = {
        "kind": "earn",
        "points": 1000,
        "occurred_at": datetime.now(UTC),
        "source": "manual",
        **overrides,
    }
    return LedgerEvent(account_id=account.id, **fields)


def assert_rejected(db: Session, row: object, constraint: str) -> None:
    """Insert the row and expect Postgres to reject it with the named constraint."""
    with pytest.raises(IntegrityError) as exc_info:
        # A savepoint, so the failed insert rolls back without losing the test's earlier rows.
        with db.begin_nested():
            db.add(row)
            db.flush()
    # orig is the driver's own exception; narrow it so .diag is known to exist.
    orig = exc_info.value.orig
    assert isinstance(orig, errors.IntegrityError)
    assert orig.diag.constraint_name == constraint


def test_app_role_can_insert_a_program(db: Session) -> None:
    program = Program(name="Chase Ultimate Rewards", kind="bank", currency_name="UR points")
    db.add(program)
    db.flush()

    assert program.id is not None


@pytest.mark.parametrize("kind", ["bank", "hotel", "airline", "other"])
def test_program_kind_accepts(db: Session, kind: str) -> None:
    db.add(Program(name=f"{kind} program", kind=kind, currency_name="points"))
    db.flush()


def test_program_kind_must_be_known(db: Session) -> None:
    program = Program(name="Cruise Club", kind="cruise", currency_name="points")
    assert_rejected(db, program, "ck_programs_kind")


def test_member_ref_keeps_only_last_4(db: Session, account: Account) -> None:
    full_number = Account(opened_on=OPENED_ON, program_id=account.program_id, member_ref="123456789")
    assert_rejected(db, full_number, "ck_accounts_member_ref_last_4")


def test_second_active_account_in_a_program_is_rejected(db: Session, account: Account) -> None:
    second = Account(opened_on=OPENED_ON, program_id=account.program_id)
    assert_rejected(db, second, "uq_accounts_program_id_not_closed")


def test_one_account_per_program_index_counts_every_status_except_closed(db: Session) -> None:
    # ck_accounts_status allows only active and closed today, so no row can show the
    # difference from "= 'active'"; pin the predicate itself so a future status still counts.
    query = text("SELECT indexdef FROM pg_indexes WHERE indexname = :name")

    indexdef = db.execute(query, {"name": "uq_accounts_program_id_not_closed"}).scalar_one()

    assert "WHERE (status <> 'closed'::text)" in indexdef


def test_closed_account_cannot_be_reactivated_beside_an_active_one(
    db: Session, account: Account
) -> None:
    account.status = "closed"
    db.flush()
    db.add(Account(opened_on=OPENED_ON, program_id=account.program_id))
    db.flush()

    # Rejoining means a new account, so the old one can't come back while the new one is active.
    account.status = "active"
    with pytest.raises(IntegrityError) as exc_info:
        with db.begin_nested():
            db.flush()

    orig = exc_info.value.orig
    assert isinstance(orig, errors.UniqueViolation)
    assert orig.diag.constraint_name == "uq_accounts_program_id_not_closed"


def test_snapshot_points_cannot_be_negative(db: Session, account: Account) -> None:
    snapshot = BalanceSnapshot(
        account_id=account.id, points=-1, balance_as_of=datetime.now(UTC), source="manual"
    )
    assert_rejected(db, snapshot, "ck_balance_snapshots_points_not_negative")


def test_event_kind_must_be_known(db: Session, account: Account) -> None:
    assert_rejected(db, make_event(account, kind="gift"), "ck_ledger_events_kind")


@pytest.mark.parametrize(
    ("kind", "points"),
    [
        ("earn", 500),
        ("transfer_in", 500),
        ("burn", -500),
        ("transfer_out", -500),
        ("expire", -500),
        ("adjust", 500),
        ("adjust", -500),
    ],
)
def test_sign_matches_kind_accepts(db: Session, account: Account, kind: str, points: int) -> None:
    group = uuid.uuid4() if kind.startswith("transfer") else None
    db.add(make_event(account, kind=kind, points=points, transfer_group_id=group))
    db.flush()


@pytest.mark.parametrize(
    ("kind", "points"),
    [
        ("earn", -500),
        ("transfer_in", -500),
        ("burn", 500),
        ("transfer_out", 500),
        ("expire", 500),
        ("adjust", 0),
    ],
)
def test_sign_matches_kind_rejects(db: Session, account: Account, kind: str, points: int) -> None:
    # Transfers get a group id so the sign check is the only rule being broken.
    group = uuid.uuid4() if kind.startswith("transfer") else None
    event = make_event(account, kind=kind, points=points, transfer_group_id=group)
    assert_rejected(db, event, "ck_ledger_events_sign_matches_kind")


def test_transfer_needs_a_group(db: Session, account: Account) -> None:
    event = make_event(account, kind="transfer_out", points=-500)
    assert_rejected(db, event, "ck_ledger_events_transfer_has_group")


def test_reversal_needs_a_target(db: Session, account: Account) -> None:
    event = make_event(account, kind="reversal", points=-1000)
    assert_rejected(db, event, "ck_ledger_events_reversal_has_target")


def test_only_a_reversal_may_have_a_target(db: Session, account: Account) -> None:
    original = make_event(account)
    db.add(original)
    db.flush()

    event = make_event(account, reverses_event_id=original.id)
    assert_rejected(db, event, "ck_ledger_events_reversal_has_target")


def test_an_event_can_be_reversed_only_once(db: Session, account: Account) -> None:
    original = make_event(account)
    db.add(original)
    db.flush()
    db.add(make_event(account, kind="reversal", points=-1000, reverses_event_id=original.id))
    db.flush()

    second = make_event(account, kind="reversal", points=-1000, reverses_event_id=original.id)
    assert_rejected(db, second, "uq_ledger_events_reverses_event_id")


def test_a_snapshot_can_have_only_one_adjust(db: Session, account: Account) -> None:
    snapshot = BalanceSnapshot(
        account_id=account.id, points=0, balance_as_of=datetime.now(UTC), source="manual"
    )
    db.add(snapshot)
    db.flush()
    db.add(make_event(account, kind="adjust", source="reconciliation", snapshot_id=snapshot.id))
    db.flush()

    second = make_event(account, kind="adjust", source="reconciliation", snapshot_id=snapshot.id)
    assert_rejected(db, second, "uq_ledger_events_snapshot_id")


def make_review_item(db: Session, account: Account, kind: str = "event") -> ReviewItem:
    item = ReviewItem(kind=kind, account_id=account.id, request={})
    db.add(item)
    db.flush()
    return item


def test_review_item_kind_must_be_known(db: Session, account: Account) -> None:
    item = ReviewItem(kind="refund", account_id=account.id, request={})
    assert_rejected(db, item, "ck_review_items_kind")


def test_resolution_action_must_be_known(db: Session, account: Account) -> None:
    item = make_review_item(db, account)

    resolution = ReviewResolution(review_item_id=item.id, action="approve")
    assert_rejected(db, resolution, "ck_review_resolutions_action")


def make_resolution(
    db: Session,
    item: ReviewItem,
    supersedes: ReviewResolution | None = None,
    action: str = "missing",
    **fields: object,
) -> ReviewResolution:
    resolution = ReviewResolution(
        review_item_id=item.id,
        action=action,
        supersedes_resolution_id=supersedes.id if supersedes is not None else None,
        **fields,
    )
    db.add(resolution)
    db.flush()
    return resolution


def test_a_review_item_can_have_only_one_first_resolution(db: Session, account: Account) -> None:
    item = make_review_item(db, account)
    make_resolution(db, item)

    second = ReviewResolution(review_item_id=item.id, action="dismiss")
    assert_rejected(db, second, "uq_review_resolutions_review_item_id_first")


def test_a_resolution_can_supersede_the_items_earlier_one(db: Session, account: Account) -> None:
    item = make_review_item(db, account)
    first = make_resolution(db, item)

    second = make_resolution(db, item, supersedes=first, action="already_counted")

    assert second.supersedes_resolution_id == first.id


def test_a_resolution_can_be_superseded_only_once(db: Session, account: Account) -> None:
    item = make_review_item(db, account)
    first = make_resolution(db, item)
    make_resolution(db, item, supersedes=first)

    racing = ReviewResolution(
        review_item_id=item.id, action="dismiss", supersedes_resolution_id=first.id
    )
    assert_rejected(db, racing, "uq_review_resolutions_supersedes_resolution_id")


def test_a_resolution_cannot_supersede_another_items(db: Session, account: Account) -> None:
    other_item = make_review_item(db, account)
    other = make_resolution(db, other_item)
    item = make_review_item(db, account)
    make_resolution(db, item)

    crossed = ReviewResolution(
        review_item_id=item.id, action="dismiss", supersedes_resolution_id=other.id
    )
    assert_rejected(db, crossed, "fk_review_resolutions_supersedes_resolution_id")


def test_an_event_can_link_only_to_an_existing_resolution(db: Session, account: Account) -> None:
    item = make_review_item(db, account)

    event = make_event(account, review_item_id=item.id, review_resolution_id=999_999)
    assert_rejected(db, event, "fk_ledger_events_review_resolution_id_review_resolutions")


def test_an_event_cannot_name_another_items_resolution(db: Session, account: Account) -> None:
    other = make_resolution(db, make_review_item(db, account))
    item = make_review_item(db, account)

    event = make_event(account, review_item_id=item.id, review_resolution_id=other.id)
    assert_rejected(db, event, "fk_ledger_events_review_resolution_id_review_resolutions")


@pytest.mark.parametrize("missing", ["review_item_id", "review_resolution_id"])
def test_an_event_names_its_review_item_and_resolution_together(
    db: Session, account: Account, missing: str
) -> None:
    item = make_review_item(db, account)
    resolution = make_resolution(db, item)
    links = {"review_item_id": item.id, "review_resolution_id": resolution.id}
    del links[missing]

    event = make_event(account, **links)
    assert_rejected(db, event, "fk_ledger_events_review_resolution_id_review_resolutions")


def test_events_can_link_to_a_resolution(db: Session, account: Account) -> None:
    item = make_review_item(db, account)
    resolution = make_resolution(db, item)

    db.add_all(
        [
            make_event(account, review_item_id=item.id, review_resolution_id=resolution.id)
            for _ in range(2)
        ]
    )
    db.flush()


def test_a_snapshot_is_stored_by_only_one_resolution(db: Session, account: Account) -> None:
    snapshot = BalanceSnapshot(
        account_id=account.id, points=0, balance_as_of=datetime.now(UTC), source="manual"
    )
    first = make_review_item(db, account, "snapshot")
    second = make_review_item(db, account, "snapshot")
    db.add(snapshot)
    db.flush()
    make_resolution(db, first, action="history", snapshot_id=snapshot.id)

    duplicate = ReviewResolution(review_item_id=second.id, action="history", snapshot_id=snapshot.id)
    assert_rejected(db, duplicate, "uq_review_resolutions_snapshot_id")


def test_reimporting_the_same_row_is_rejected(db: Session, account: Account) -> None:
    db.add(make_event(account, source="csv", external_ref="row-1"))
    db.flush()

    duplicate = make_event(account, source="csv", external_ref="row-1")
    assert_rejected(db, duplicate, "uq_ledger_events_source_external_ref")


def test_events_without_external_ref_never_conflict(db: Session, account: Account) -> None:
    db.add_all([make_event(account), make_event(account)])
    db.flush()


@pytest.mark.parametrize(
    "statement",
    [
        update(LedgerEvent).values(note="edited"),
        delete(LedgerEvent),
        update(BalanceSnapshot).values(points=0),
        delete(BalanceSnapshot),
        update(ReviewItem).values(kind="event"),
        delete(ReviewItem),
        update(ReviewResolution).values(action="dismiss"),
        delete(ReviewResolution),
    ],
    ids=[
        "update ledger_events",
        "delete ledger_events",
        "update snapshots",
        "delete snapshots",
        "update review_items",
        "delete review_items",
        "update review_resolutions",
        "delete review_resolutions",
    ],
)
def test_app_role_cannot_change_history(db: Session, statement: Executable) -> None:
    # Postgres checks privileges before it looks for rows, so no rows are needed.
    with pytest.raises(ProgrammingError) as exc_info:
        with db.begin_nested():
            db.execute(statement)
    assert isinstance(exc_info.value.orig, errors.InsufficientPrivilege)


def test_app_role_cannot_delete_transfer_ratios(db: Session) -> None:
    # Ratios are edited, never deleted, like accounts.
    with pytest.raises(ProgrammingError) as exc_info:
        with db.begin_nested():
            db.execute(delete(TransferRatio))
    assert isinstance(exc_info.value.orig, errors.InsufficientPrivilege)


def test_app_role_can_edit_a_transfer_ratio(db: Session, account: Account) -> None:
    hyatt = Program(name="World of Hyatt", kind="hotel", currency_name="points")
    db.add(hyatt)
    db.flush()
    ratio = TransferRatio(
        from_program_id=account.program_id, to_program_id=hyatt.id, from_units=1, to_units=1
    )
    db.add(ratio)
    db.flush()

    db.execute(update(TransferRatio).values(to_units=2))

    db.refresh(ratio)
    assert ratio.to_units == 2


def balance_of(db: Session, account: Account) -> int:
    """The account's row in the account_balances view, read as pointpilot_admin."""
    db.flush()
    query = text("SELECT points FROM account_balances WHERE account_id = :account_id")
    return db.execute(query, {"account_id": account.id}).scalar_one()


def test_balance_of_a_new_account_is_zero(db: Session, account: Account) -> None:
    # LEFT JOIN: an account with no events still has a row.
    assert balance_of(db, account) == 0


def test_balance_is_the_sum_of_events(db: Session, account: Account) -> None:
    db.add_all(
        [
            make_event(account, kind="earn", points=1000),
            make_event(account, kind="burn", points=-300),
            make_event(account, kind="adjust", points=50),
        ]
    )

    balance = balance_of(db, account)

    assert balance == 750
    # The ::BIGINT cast: without it, SUM returns NUMERIC and this would be a Decimal.
    assert type(balance) is int


def test_reversal_cancels_its_event(db: Session, account: Account) -> None:
    original = make_event(account, points=1000)
    db.add(original)
    db.flush()
    db.add(make_event(account, kind="reversal", points=-1000, reverses_event_id=original.id))

    assert balance_of(db, account) == 0


def test_transfer_moves_points_between_accounts(db: Session, account: Account) -> None:
    hyatt = Program(name="World of Hyatt", kind="hotel", currency_name="points")
    db.add(hyatt)
    db.flush()
    other = Account(opened_on=OPENED_ON, program_id=hyatt.id, member_ref="5678")
    db.add(other)
    db.flush()
    group = uuid.uuid4()
    db.add_all(
        [
            make_event(account, kind="earn", points=1000),
            make_event(account, kind="transfer_out", points=-400, transfer_group_id=group),
            make_event(other, kind="transfer_in", points=400, transfer_group_id=group),
        ]
    )

    assert balance_of(db, account) == 600
    assert balance_of(db, other) == 400
