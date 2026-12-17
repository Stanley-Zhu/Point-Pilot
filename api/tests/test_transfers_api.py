"""The /api/v1/transfers route, called over HTTP through TestClient."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, LedgerEvent

HYATT = {"name": "World of Hyatt", "kind": "hotel", "currency_name": "points"}
CHASE = {"name": "Chase Ultimate Rewards", "kind": "bank", "currency_name": "points"}
OPENED_ON = "2020-01-01"
OCCURRED_AT = "2026-11-01T09:30:00Z"
# After every opened_on the tests use, so an earn never trips the date rule.
EARNED_AT = "2026-12-05T00:00:00Z"
TRANSFERS_URL = "/api/v1/transfers"


def create_program(client: TestClient, program: dict[str, str]) -> int:
    response = client.post("/api/v1/programs", json=program)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_account(client: TestClient, program_id: int, opened_on: str = OPENED_ON) -> int:
    response = client.post(
        "/api/v1/accounts", json={"program_id": program_id, "opened_on": opened_on}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_ratio(
    client: TestClient, from_program_id: int, to_program_id: int, from_units: int, to_units: int
) -> None:
    body = {
        "from_program_id": from_program_id,
        "to_program_id": to_program_id,
        "from_units": from_units,
        "to_units": to_units,
    }
    response = client.post("/api/v1/transfer-ratios", json=body)
    assert response.status_code == 201, response.text


def create_earn(client: TestClient, account_id: int, points: int) -> None:
    body = {"kind": "earn", "points": points, "occurred_at": EARNED_AT}
    response = client.post(f"/api/v1/accounts/{account_id}/events", json=body)
    assert response.status_code == 201, response.text


def create_pair(
    client: TestClient,
    *,
    balance: int = 10_000,
    from_units: int = 1,
    to_units: int = 1,
    from_opened_on: str = OPENED_ON,
    to_opened_on: str = OPENED_ON,
) -> tuple[int, int]:
    """A funded Chase account and a Hyatt account, with a Chase-to-Hyatt ratio (1:1 by default)."""
    chase_program = create_program(client, CHASE)
    hyatt_program = create_program(client, HYATT)
    create_ratio(client, chase_program, hyatt_program, from_units, to_units)
    chase = create_account(client, chase_program, from_opened_on)
    hyatt = create_account(client, hyatt_program, to_opened_on)
    if balance:
        create_earn(client, chase, balance)
    return chase, hyatt


def transfer_body(from_id: int, to_id: int, **overrides: object) -> dict[str, object]:
    """A valid 1:1 transfer; tests override only the fields they are checking."""
    return {
        "from_account_id": from_id,
        "to_account_id": to_id,
        "points_out": 2_000,
        "points_in": 2_000,
        "occurred_at": OCCURRED_AT,
        **overrides,
    }


def create_transfer(
    client: TestClient, from_id: int, to_id: int, **overrides: object
) -> dict[str, Any]:
    response = client.post(TRANSFERS_URL, json=transfer_body(from_id, to_id, **overrides))
    assert response.status_code == 201, response.text
    return response.json()


def close(db: Session, account_id: int) -> None:
    db.get_one(Account, account_id).status = "closed"
    # Committed (to the test's savepoint), so the route's rollback keeps it.
    db.commit()


def reverse(client: TestClient, account_id: int, event_id: int) -> list[dict[str, Any]]:
    response = client.post(f"/api/v1/accounts/{account_id}/events/{event_id}/reversal")
    assert response.status_code == 201, response.text
    return response.json()["reversals"]


def points_of(client: TestClient, account_id: int) -> int:
    balances = client.get("/api/v1/balances").json()["accounts"]
    return next(a["points"] for a in balances if a["account_id"] == account_id)


def transfer_event_count(db: Session) -> int:
    query = select(func.count()).where(LedgerEvent.transfer_group_id.is_not(None))
    return db.scalar(query) or 0


def test_transfer_returns_both_legs_with_every_column(client: TestClient) -> None:
    chase, hyatt = create_pair(client)

    transfer = create_transfer(client, chase, hyatt, note="Hyatt award")

    group = transfer["transfer_group_id"]
    out_leg, in_leg = transfer["events"]
    shared = {
        "occurred_at": OCCURRED_AT,
        "source": "manual",
        "external_ref": None,
        "note": "Hyatt award",
        "transfer_group_id": group,
        "reverses_event_id": None,
        "snapshot_id": None,
        "review_item_id": None,
        "review_resolution_id": None,
    }
    assert out_leg == {
        "id": out_leg["id"],
        "account_id": chase,
        "kind": "transfer_out",
        "points": -2_000,
        "recorded_at": out_leg["recorded_at"],
        **shared,
    }
    assert in_leg == {
        "id": in_leg["id"],
        "account_id": hyatt,
        "kind": "transfer_in",
        "points": 2_000,
        "recorded_at": in_leg["recorded_at"],
        **shared,
    }


def test_each_transfer_gets_its_own_group(client: TestClient) -> None:
    chase, hyatt = create_pair(client)

    first = create_transfer(client, chase, hyatt)
    second = create_transfer(client, chase, hyatt)

    assert first["transfer_group_id"] != second["transfer_group_id"]


def test_transfer_saves_both_legs(client: TestClient, db: Session) -> None:
    chase, hyatt = create_pair(client)

    transfer = create_transfer(client, chase, hyatt)

    saved = [db.get_one(LedgerEvent, event["id"]) for event in transfer["events"]]
    assert [(e.account_id, e.points) for e in saved] == [(chase, -2_000), (hyatt, 2_000)]


def test_note_defaults_to_null_on_both_legs(client: TestClient) -> None:
    chase, hyatt = create_pair(client)

    transfer = create_transfer(client, chase, hyatt)

    assert [event["note"] for event in transfer["events"]] == [None, None]


def test_transfer_moves_points_between_the_balances(client: TestClient) -> None:
    chase, hyatt = create_pair(client, balance=5_000)

    create_transfer(client, chase, hyatt)

    assert (points_of(client, chase), points_of(client, hyatt)) == (3_000, 2_000)


def test_transfer_at_a_ratio_records_each_side_amount(client: TestClient) -> None:
    # 3:1, as some banks transfer to hotels.
    chase, hyatt = create_pair(client, from_units=3, to_units=1)

    transfer = create_transfer(client, chase, hyatt, points_out=3_000, points_in=1_000)

    assert [event["points"] for event in transfer["events"]] == [-3_000, 1_000]


def test_transfer_with_a_bonus_adds_it_to_points_in(client: TestClient) -> None:
    chase, hyatt = create_pair(client)

    transfer = create_transfer(
        client, chase, hyatt, points_out=1_000, points_in=1_300, bonus_percent=30
    )

    assert [event["points"] for event in transfer["events"]] == [-1_000, 1_300]


def test_points_in_is_rounded_down_to_a_whole_point(client: TestClient) -> None:
    chase, hyatt = create_pair(client, from_units=3, to_units=1)

    # 1,000 / 3 is 333.33, and programs don't award fractions.
    transfer = create_transfer(client, chase, hyatt, points_out=1_000, points_in=333)

    assert [event["points"] for event in transfer["events"]] == [-1_000, 333]


def test_points_in_that_does_not_match_the_ratio_is_unprocessable(client: TestClient) -> None:
    chase, hyatt = create_pair(client, from_units=3, to_units=1)

    response = client.post(TRANSFERS_URL, json=transfer_body(chase, hyatt, points_in=2_000))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "points_in must be 666 for 2000 points_out at 3:1 with a 0% bonus."
    )


@pytest.mark.parametrize("bonus_percent", [-1, 1_001])
def test_bonus_outside_0_to_1000_is_unprocessable(client: TestClient, bonus_percent: int) -> None:
    chase, hyatt = create_pair(client)
    body = transfer_body(chase, hyatt, bonus_percent=bonus_percent)

    response = client.post(TRANSFERS_URL, json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "bonus_percent"]


def test_transfer_without_a_ratio_for_the_pair_is_unprocessable(client: TestClient) -> None:
    chase_program = create_program(client, CHASE)
    hyatt_program = create_program(client, HYATT)
    chase = create_account(client, chase_program)
    hyatt = create_account(client, hyatt_program)
    create_earn(client, chase, 10_000)

    response = client.post(TRANSFERS_URL, json=transfer_body(chase, hyatt))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"No transfer ratio from program {chase_program} to program {hyatt_program}."
    )


def test_ratio_is_one_way(client: TestClient) -> None:
    chase, hyatt = create_pair(client)
    create_earn(client, hyatt, 10_000)

    response = client.post(TRANSFERS_URL, json=transfer_body(hyatt, chase))

    assert response.status_code == 422
    assert response.json()["detail"].startswith("No transfer ratio from program")


def test_transfer_of_the_whole_balance_is_allowed(client: TestClient) -> None:
    chase, hyatt = create_pair(client, balance=2_000)

    create_transfer(client, chase, hyatt)

    assert points_of(client, chase) == 0


def test_transfer_beyond_the_source_balance_is_unprocessable(client: TestClient) -> None:
    chase, hyatt = create_pair(client, balance=1_999)

    response = client.post(TRANSFERS_URL, json=transfer_body(chase, hyatt))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"points_out must not exceed account {chase}'s balance, 1999."
    )


def test_transfer_from_an_account_with_no_events_is_unprocessable(client: TestClient) -> None:
    chase, hyatt = create_pair(client, balance=0)

    response = client.post(TRANSFERS_URL, json=transfer_body(chase, hyatt))

    assert response.status_code == 422
    assert response.json()["detail"] == f"points_out must not exceed account {chase}'s balance, 0."


@pytest.mark.parametrize("closed_side", ["from_account_id", "to_account_id"])
def test_transfer_with_a_closed_account_is_unprocessable(
    client: TestClient, db: Session, closed_side: str
) -> None:
    chase, hyatt = create_pair(client)
    closed = chase if closed_side == "from_account_id" else hyatt
    close(db, closed)

    response = client.post(TRANSFERS_URL, json=transfer_body(chase, hyatt))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"{closed_side} must be an active account; account {closed} is closed."
    )


def test_transfer_between_accounts_on_the_same_program_is_unprocessable(
    client: TestClient, db: Session
) -> None:
    chase, _ = create_pair(client)
    program_id = db.get_one(Account, chase).program_id
    close(db, chase)
    # Only one open account per program, so the other is a rejoined one.
    rejoined = create_account(client, program_id)

    response = client.post(TRANSFERS_URL, json=transfer_body(chase, rejoined))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "to_account_id must be on a different program from from_account_id."
    )


def test_transfer_to_the_same_account_is_unprocessable(client: TestClient) -> None:
    chase, _ = create_pair(client)

    response = client.post(TRANSFERS_URL, json=transfer_body(chase, chase))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "to_account_id must be a different account from from_account_id."
    )


@pytest.mark.parametrize("field", ["from_account_id", "to_account_id"])
def test_unknown_account_is_unprocessable_and_names_the_field(
    client: TestClient, field: str
) -> None:
    chase, hyatt = create_pair(client)
    body = transfer_body(chase, hyatt, **{field: 999_999_999})

    response = client.post(TRANSFERS_URL, json=body)

    assert response.status_code == 422
    assert response.json()["detail"] == f"{field}: account 999999999 not found."


@pytest.mark.parametrize("field", ["from_account_id", "to_account_id"])
@pytest.mark.parametrize("account_id", [0, 2**63])
def test_account_id_outside_bigint_is_rejected_before_the_database(
    client: TestClient, field: str, account_id: int
) -> None:
    chase, hyatt = create_pair(client)
    body = transfer_body(chase, hyatt, **{field: account_id})

    response = client.post(TRANSFERS_URL, json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize("field", ["points_out", "points_in"])
@pytest.mark.parametrize("points", [0, -2_000, 10**12 + 1])
def test_points_that_are_not_positive_or_past_the_cap_are_unprocessable(
    client: TestClient, field: str, points: int
) -> None:
    chase, hyatt = create_pair(client)
    body = transfer_body(chase, hyatt, **{field: points})

    response = client.post(TRANSFERS_URL, json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


def test_points_at_the_cap_are_accepted(client: TestClient) -> None:
    chase, hyatt = create_pair(client, balance=10**12)

    transfer = create_transfer(client, chase, hyatt, points_out=10**12, points_in=10**12)

    assert [event["points"] for event in transfer["events"]] == [-(10**12), 10**12]


@pytest.mark.parametrize("opened_late", ["from", "to"])
def test_occurred_at_before_either_accounts_opened_on_is_unprocessable(
    client: TestClient, opened_late: str
) -> None:
    late_date = "2026-12-01"
    chase, hyatt = create_pair(
        client,
        from_opened_on=late_date if opened_late == "from" else OPENED_ON,
        to_opened_on=late_date if opened_late == "to" else OPENED_ON,
    )
    late = chase if opened_late == "from" else hyatt

    response = client.post(TRANSFERS_URL, json=transfer_body(chase, hyatt))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"occurred_at must not be before account {late}'s opened_on, 2026-12-01."
    )


@pytest.mark.parametrize("opened_late", ["from", "to"])
def test_rejected_transfer_saves_neither_leg(
    client: TestClient, db: Session, opened_late: str
) -> None:
    chase, hyatt = create_pair(
        client,
        from_opened_on="2026-12-01" if opened_late == "from" else OPENED_ON,
        to_opened_on="2026-12-01" if opened_late == "to" else OPENED_ON,
    )

    client.post(TRANSFERS_URL, json=transfer_body(chase, hyatt))

    assert transfer_event_count(db) == 0


def test_failed_transfer_leaves_the_session_usable(client: TestClient) -> None:
    chase, hyatt = create_pair(client, balance=2_000)
    client.post(TRANSFERS_URL, json=transfer_body(chase, hyatt, points_out=5_000))

    transfer = create_transfer(client, chase, hyatt)

    assert len(transfer["events"]) == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("from_account_id", "chase"),
        ("to_account_id", None),
        ("points_out", "lots"),
        ("points_out", 1.5),
        ("points_in", None),
        ("points_in", [1_000]),
        ("occurred_at", "yesterday"),
        ("occurred_at", "2026-11-01T09:30:00"),
        ("note", 42),
        ("bonus_percent", "some"),
        ("bonus_percent", 2.5),
    ],
)
def test_wrong_body_types_are_unprocessable(client: TestClient, field: str, value: object) -> None:
    chase, hyatt = create_pair(client)
    body = transfer_body(chase, hyatt, **{field: value})

    response = client.post(TRANSFERS_URL, json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize(
    "field", ["from_account_id", "to_account_id", "points_out", "points_in", "occurred_at"]
)
def test_missing_required_field_is_unprocessable(client: TestClient, field: str) -> None:
    chase, hyatt = create_pair(client)
    body = transfer_body(chase, hyatt)
    del body[field]

    response = client.post(TRANSFERS_URL, json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


def test_source_in_the_body_is_ignored(client: TestClient) -> None:
    chase, hyatt = create_pair(client)

    transfer = create_transfer(client, chase, hyatt, source="email")

    assert [event["source"] for event in transfer["events"]] == ["manual", "manual"]


@pytest.mark.parametrize("leg", [0, 1], ids=["from the out leg", "from the in leg"])
def test_undoing_either_leg_reverses_the_whole_transfer(client: TestClient, leg: int) -> None:
    chase, hyatt = create_pair(client)
    out_leg, in_leg = create_transfer(client, chase, hyatt)["events"]
    target = (out_leg, in_leg)[leg]

    reversals = reverse(client, target["account_id"], target["id"])

    assert [(r["account_id"], r["points"], r["reverses_event_id"]) for r in reversals] == [
        (chase, 2_000, out_leg["id"]),
        (hyatt, -2_000, in_leg["id"]),
    ]


@pytest.mark.parametrize("leg", [0, 1], ids=["from the out leg", "from the in leg"])
def test_undoing_a_transfer_restores_both_balances(client: TestClient, leg: int) -> None:
    chase, hyatt = create_pair(client, balance=5_000, from_units=3, to_units=1)
    events = create_transfer(client, chase, hyatt, points_out=3_000, points_in=1_000)["events"]
    target = events[leg]

    reverse(client, target["account_id"], target["id"])

    assert (points_of(client, chase), points_of(client, hyatt)) == (5_000, 0)
