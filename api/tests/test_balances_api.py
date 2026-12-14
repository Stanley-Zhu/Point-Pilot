"""The /api/v1/balances route, called over HTTP through TestClient.

Tests write ledger events through the session directly, since the API can't record every kind
(transfers, for one) and these tests are about the sum, not how events get in.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Account, LedgerEvent, Program


def add_program(db: Session, name: str, kind: str = "hotel", **fields: object) -> Program:
    program = Program(name=name, kind=kind, currency_name="points", **fields)
    db.add(program)
    db.flush()
    return program


def add_account(db: Session, program: Program, **fields: object) -> Account:
    account = Account(program_id=program.id, **{"opened_on": date(2020, 1, 1), **fields})
    db.add(account)
    db.flush()
    return account


def add_event(db: Session, account: Account, kind: str, points: int, **fields: object) -> LedgerEvent:
    event = LedgerEvent(
        account_id=account.id,
        kind=kind,
        points=points,
        occurred_at=datetime.now(UTC),
        source="manual",
        **fields,
    )
    db.add(event)
    db.flush()
    return event


def get_balances(client: TestClient) -> list[dict[str, Any]]:
    response = client.get("/api/v1/balances")
    assert response.status_code == 200, response.text
    return response.json()["accounts"]


def test_no_accounts_returns_an_empty_list(client: TestClient) -> None:
    response = client.get("/api/v1/balances")

    assert response.status_code == 200
    assert response.json() == {"accounts": []}


def test_returns_the_account_with_its_program_and_points(client: TestClient, db: Session) -> None:
    hyatt = add_program(db, "World of Hyatt", expiry_rule="24 months of inactivity")
    account = add_account(db, hyatt, member_ref="1234", expires_at=datetime(2027, 6, 30).date())
    add_event(db, account, "adjust", 40_000)

    assert get_balances(client) == [
        {
            "account_id": account.id,
            "program_id": hyatt.id,
            "program_name": "World of Hyatt",
            "program_kind": "hotel",
            "currency_name": "points",
            "member_ref": "1234",
            "status": "active",
            "expires_at": "2027-06-30",
            "expiry_rule": "24 months of inactivity",
            "points": 40_000,
        }
    ]


def test_account_with_no_events_has_zero_points_and_null_optionals(
    client: TestClient, db: Session
) -> None:
    hyatt = add_program(db, "World of Hyatt")
    account = add_account(db, hyatt)

    assert get_balances(client) == [
        {
            "account_id": account.id,
            "program_id": hyatt.id,
            "program_name": "World of Hyatt",
            "program_kind": "hotel",
            "currency_name": "points",
            "member_ref": None,
            "status": "active",
            "expires_at": None,
            "expiry_rule": None,
            "points": 0,
        }
    ]


def test_a_negative_balance_is_returned_as_is(client: TestClient, db: Session) -> None:
    # Not clamped to 0: a negative sum means the ledger is missing an event, and that should show.
    account = add_account(db, add_program(db, "World of Hyatt"))
    add_event(db, account, "adjust", -500)

    assert [a["points"] for a in get_balances(client)] == [-500]


def test_points_are_the_sum_of_the_ledger(client: TestClient, db: Session) -> None:
    account = add_account(db, add_program(db, "World of Hyatt"))
    add_event(db, account, "earn", 5_000)
    add_event(db, account, "burn", -1_200)
    mistake = add_event(db, account, "earn", 999)
    add_event(db, account, "reversal", -999, reverses_event_id=mistake.id)

    assert [a["points"] for a in get_balances(client)] == [3_800]


def test_a_transfer_moves_points_between_accounts(client: TestClient, db: Session) -> None:
    chase = add_account(db, add_program(db, "Chase Ultimate Rewards", kind="bank"))
    hyatt = add_account(db, add_program(db, "World of Hyatt"))
    add_event(db, chase, "earn", 50_000)
    group = uuid.uuid4()
    add_event(db, chase, "transfer_out", -20_000, transfer_group_id=group)
    add_event(db, hyatt, "transfer_in", 20_000, transfer_group_id=group)

    points = {a["account_id"]: a["points"] for a in get_balances(client)}

    assert points == {chase.id: 30_000, hyatt.id: 20_000}


def test_ordered_by_program_name_then_account_id(client: TestClient, db: Session) -> None:
    hyatt = add_program(db, "World of Hyatt")
    chase = add_program(db, "Chase Ultimate Rewards", kind="bank")
    hyatt_1 = add_account(db, hyatt)
    chase_1 = add_account(db, chase)
    # Closed, since a program has at most one account that isn't closed.
    hyatt_2 = add_account(db, hyatt, status="closed")

    ids = [a["account_id"] for a in get_balances(client)]

    assert ids == [chase_1.id, hyatt_1.id, hyatt_2.id]


def test_closed_accounts_are_included_with_their_status(client: TestClient, db: Session) -> None:
    account = add_account(db, add_program(db, "World of Hyatt"), status="closed")
    add_event(db, account, "adjust", 700)

    balances = get_balances(client)

    assert [(a["status"], a["points"]) for a in balances] == [("closed", 700)]
