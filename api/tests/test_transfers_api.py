"""The /api/v1/transfers route, called over HTTP through TestClient."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LedgerEvent

HYATT = {"name": "World of Hyatt", "kind": "hotel", "currency_name": "points"}
CHASE = {"name": "Chase Ultimate Rewards", "kind": "bank", "currency_name": "points"}
OPENED_ON = "2020-01-01"
OCCURRED_AT = "2026-11-01T09:30:00Z"
TRANSFERS_URL = "/api/v1/transfers"


def create_account(
    client: TestClient, program: dict[str, str] = HYATT, opened_on: str = OPENED_ON
) -> int:
    created = client.post("/api/v1/programs", json=program)
    assert created.status_code == 201, created.text
    # Opened well before OCCURRED_AT by default, so only the opened_on tests run into it.
    account = client.post(
        "/api/v1/accounts", json={"program_id": created.json()["id"], "opened_on": opened_on}
    )
    assert account.status_code == 201, account.text
    return account.json()["id"]


def create_pair(client: TestClient) -> tuple[int, int]:
    """A bank account to transfer from and a hotel account to transfer to."""
    return create_account(client, CHASE), create_account(client, HYATT)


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


def create_earn(client: TestClient, account_id: int, points: int) -> None:
    body = {"kind": "earn", "points": points, "occurred_at": OCCURRED_AT}
    response = client.post(f"/api/v1/accounts/{account_id}/events", json=body)
    assert response.status_code == 201, response.text


def reverse(client: TestClient, account_id: int, event_id: int) -> list[dict[str, Any]]:
    response = client.post(f"/api/v1/accounts/{account_id}/events/{event_id}/reversal")
    assert response.status_code == 201, response.text
    return response.json()["reversals"]


def points_of(client: TestClient, account_id: int) -> int:
    balances = client.get("/api/v1/balances").json()["accounts"]
    return next(a["points"] for a in balances if a["account_id"] == account_id)


def event_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(LedgerEvent)) or 0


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

    saved = [db.get(LedgerEvent, event["id"]) for event in transfer["events"]]
    assert [(e.account_id, e.points) for e in saved if e is not None] == [
        (chase, -2_000),
        (hyatt, 2_000),
    ]


def test_note_defaults_to_null_on_both_legs(client: TestClient) -> None:
    chase, hyatt = create_pair(client)

    transfer = create_transfer(client, chase, hyatt)

    assert [event["note"] for event in transfer["events"]] == [None, None]


def test_transfer_moves_points_between_the_balances(client: TestClient) -> None:
    chase, hyatt = create_pair(client)
    create_earn(client, chase, 5_000)

    create_transfer(client, chase, hyatt)

    assert (points_of(client, chase), points_of(client, hyatt)) == (3_000, 2_000)


def test_transfer_at_a_ratio_records_each_side_amount(client: TestClient) -> None:
    chase, hyatt = create_pair(client)

    # 3:1, as some banks transfer to hotels.
    transfer = create_transfer(client, chase, hyatt, points_out=3_000, points_in=1_000)

    assert [event["points"] for event in transfer["events"]] == [-3_000, 1_000]


def test_transfer_leaving_the_source_negative_is_allowed(client: TestClient) -> None:
    chase, hyatt = create_pair(client)

    create_transfer(client, chase, hyatt)

    # Hand-entered balances may be incomplete, so a negative balance isn't refused.
    assert points_of(client, chase) == -2_000


def test_transfer_to_the_same_account_is_unprocessable(client: TestClient) -> None:
    chase = create_account(client, CHASE)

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
    chase, hyatt = create_pair(client)

    transfer = create_transfer(client, chase, hyatt, points_out=10**12, points_in=10**12)

    assert [event["points"] for event in transfer["events"]] == [-(10**12), 10**12]


@pytest.mark.parametrize("opened_late", ["from", "to"])
def test_occurred_at_before_either_accounts_opened_on_is_unprocessable(
    client: TestClient, opened_late: str
) -> None:
    late = create_account(client, CHASE, opened_on="2026-12-01")
    early = create_account(client, HYATT)
    from_id, to_id = (late, early) if opened_late == "from" else (early, late)

    response = client.post(TRANSFERS_URL, json=transfer_body(from_id, to_id))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"occurred_at must not be before account {late}'s opened_on, 2026-12-01."
    )


@pytest.mark.parametrize("opened_late", ["from", "to"])
def test_rejected_transfer_saves_neither_leg(
    client: TestClient, db: Session, opened_late: str
) -> None:
    late = create_account(client, CHASE, opened_on="2026-12-01")
    early = create_account(client, HYATT)
    from_id, to_id = (late, early) if opened_late == "from" else (early, late)

    client.post(TRANSFERS_URL, json=transfer_body(from_id, to_id))

    assert event_count(db) == 0


def test_failed_transfer_leaves_the_session_usable(client: TestClient) -> None:
    late = create_account(client, CHASE, opened_on="2026-12-01")
    early = create_account(client, HYATT)
    client.post(TRANSFERS_URL, json=transfer_body(early, late))

    transfer = create_transfer(client, late, early, occurred_at="2026-12-02T00:00:00Z")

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
    chase, hyatt = create_pair(client)
    create_earn(client, chase, 5_000)
    events = create_transfer(client, chase, hyatt, points_out=3_000, points_in=1_000)["events"]
    target = events[leg]

    reverse(client, target["account_id"], target["id"])

    assert (points_of(client, chase), points_of(client, hyatt)) == (5_000, 0)
