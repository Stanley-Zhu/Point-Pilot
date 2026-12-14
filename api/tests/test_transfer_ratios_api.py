"""The /api/v1/transfer-ratios routes, called over HTTP through TestClient."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import TransferRatio

HYATT = {"name": "World of Hyatt", "kind": "hotel", "currency_name": "points"}
CHASE = {"name": "Chase Ultimate Rewards", "kind": "bank", "currency_name": "points"}
RATIOS_URL = "/api/v1/transfer-ratios"


def create_program(client: TestClient, program: dict[str, str]) -> int:
    response = client.post("/api/v1/programs", json=program)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_programs(client: TestClient) -> tuple[int, int]:
    """Chase and Hyatt, the pair most tests link."""
    return create_program(client, CHASE), create_program(client, HYATT)


def ratio_body(
    from_program_id: int, to_program_id: int, /, **overrides: object
) -> dict[str, object]:
    """A valid 1:1 ratio; tests override only the fields they are checking.

    Positional-only ids, so a test can override from_program_id or to_program_id too.
    """
    return {
        "from_program_id": from_program_id,
        "to_program_id": to_program_id,
        "from_units": 1,
        "to_units": 1,
        **overrides,
    }


def create_ratio(
    client: TestClient, from_program_id: int, to_program_id: int, **overrides: object
) -> dict[str, Any]:
    response = client.post(RATIOS_URL, json=ratio_body(from_program_id, to_program_id, **overrides))
    assert response.status_code == 201, response.text
    return response.json()


def test_create_returns_the_ratio_with_its_id(client: TestClient) -> None:
    chase, hyatt = create_programs(client)

    ratio = create_ratio(client, chase, hyatt, from_units=3, to_units=1)

    assert ratio == {
        "id": ratio["id"],
        "from_program_id": chase,
        "to_program_id": hyatt,
        "from_units": 3,
        "to_units": 1,
    }


def test_create_saves_the_row(client: TestClient, db: Session) -> None:
    chase, hyatt = create_programs(client)

    ratio = create_ratio(client, chase, hyatt, from_units=1, to_units=2)

    saved = db.get_one(TransferRatio, ratio["id"])
    assert (saved.from_units, saved.to_units) == (1, 2)


def test_list_returns_ratios_by_id(client: TestClient) -> None:
    chase, hyatt = create_programs(client)
    first = create_ratio(client, chase, hyatt)
    second = create_ratio(client, hyatt, chase)

    response = client.get(RATIOS_URL)

    assert response.status_code == 200
    assert [r["id"] for r in response.json()] == [first["id"], second["id"]]


def test_list_with_no_ratios_is_empty(client: TestClient) -> None:
    response = client.get(RATIOS_URL)

    assert response.json() == []


def test_the_reverse_direction_is_its_own_ratio(client: TestClient) -> None:
    chase, hyatt = create_programs(client)
    create_ratio(client, chase, hyatt)

    reverse = create_ratio(client, hyatt, chase)

    assert (reverse["from_program_id"], reverse["to_program_id"]) == (hyatt, chase)


def test_duplicate_pair_is_a_conflict(client: TestClient) -> None:
    chase, hyatt = create_programs(client)
    create_ratio(client, chase, hyatt)

    response = client.post(RATIOS_URL, json=ratio_body(chase, hyatt, from_units=2))

    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"A transfer ratio from program {chase} to program {hyatt} already exists; edit it instead."
    )


def test_conflict_leaves_the_session_usable(client: TestClient) -> None:
    chase, hyatt = create_programs(client)
    create_ratio(client, chase, hyatt)
    client.post(RATIOS_URL, json=ratio_body(chase, hyatt))

    ratio = create_ratio(client, hyatt, chase)

    assert ratio["from_program_id"] == hyatt


def test_same_program_on_both_sides_is_unprocessable(client: TestClient) -> None:
    chase = create_program(client, CHASE)

    response = client.post(RATIOS_URL, json=ratio_body(chase, chase))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "to_program_id must be a different program from from_program_id."
    )


@pytest.mark.parametrize("field", ["from_program_id", "to_program_id"])
def test_unknown_program_is_unprocessable_and_names_the_field(
    client: TestClient, field: str
) -> None:
    chase, hyatt = create_programs(client)

    response = client.post(RATIOS_URL, json=ratio_body(chase, hyatt, **{field: 999_999_999}))

    assert response.status_code == 422
    assert response.json()["detail"] == f"{field}: program 999999999 not found."


@pytest.mark.parametrize("field", ["from_program_id", "to_program_id"])
@pytest.mark.parametrize("program_id", [0, 2**63])
def test_program_id_outside_bigint_is_rejected_before_the_database(
    client: TestClient, field: str, program_id: int
) -> None:
    chase, hyatt = create_programs(client)

    response = client.post(RATIOS_URL, json=ratio_body(chase, hyatt, **{field: program_id}))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize("field", ["from_units", "to_units"])
@pytest.mark.parametrize("units", [0, -1, 10**6 + 1])
def test_units_outside_1_to_a_million_are_unprocessable(
    client: TestClient, field: str, units: int
) -> None:
    chase, hyatt = create_programs(client)

    response = client.post(RATIOS_URL, json=ratio_body(chase, hyatt, **{field: units}))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


@pytest.mark.parametrize(
    ("field", "value"),
    [("from_program_id", "chase"), ("to_program_id", None), ("from_units", 1.5), ("to_units", "x")],
)
def test_wrong_body_types_are_unprocessable(client: TestClient, field: str, value: object) -> None:
    chase, hyatt = create_programs(client)

    response = client.post(RATIOS_URL, json=ratio_body(chase, hyatt, **{field: value}))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


def test_update_replaces_the_units(client: TestClient) -> None:
    chase, hyatt = create_programs(client)
    ratio = create_ratio(client, chase, hyatt)

    response = client.put(f"{RATIOS_URL}/{ratio['id']}", json={"from_units": 5, "to_units": 4})

    assert response.status_code == 200
    assert response.json() == {**ratio, "from_units": 5, "to_units": 4}


def test_update_saves_the_row(client: TestClient, db: Session) -> None:
    chase, hyatt = create_programs(client)
    ratio = create_ratio(client, chase, hyatt)

    client.put(f"{RATIOS_URL}/{ratio['id']}", json={"from_units": 5, "to_units": 4})

    saved = db.get_one(TransferRatio, ratio["id"])
    assert (saved.from_units, saved.to_units) == (5, 4)


def test_update_ignores_program_ids_in_the_body(client: TestClient) -> None:
    chase, hyatt = create_programs(client)
    ratio = create_ratio(client, chase, hyatt)
    body = {"from_units": 2, "to_units": 1, "from_program_id": hyatt, "to_program_id": chase}

    response = client.put(f"{RATIOS_URL}/{ratio['id']}", json=body)

    assert (response.json()["from_program_id"], response.json()["to_program_id"]) == (chase, hyatt)


@pytest.mark.parametrize("field", ["from_units", "to_units"])
def test_update_with_non_positive_units_is_unprocessable(client: TestClient, field: str) -> None:
    chase, hyatt = create_programs(client)
    ratio = create_ratio(client, chase, hyatt)
    body = {"from_units": 1, "to_units": 1, field: 0}

    response = client.put(f"{RATIOS_URL}/{ratio['id']}", json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


def test_update_unknown_ratio_is_not_found(client: TestClient) -> None:
    response = client.put(f"{RATIOS_URL}/999999999", json={"from_units": 1, "to_units": 1})

    assert response.status_code == 404
    assert response.json()["detail"] == "Transfer ratio 999999999 not found."


def test_update_id_past_bigint_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.put(f"{RATIOS_URL}/{2**63}", json={"from_units": 1, "to_units": 1})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["path", "ratio_id"]


def test_editing_a_ratio_keeps_past_transfers_amounts(client: TestClient) -> None:
    chase, hyatt = create_programs(client)
    ratio = create_ratio(client, chase, hyatt)
    chase_account = client.post(
        "/api/v1/accounts", json={"program_id": chase, "opened_on": "2020-01-01"}
    ).json()["id"]
    hyatt_account = client.post(
        "/api/v1/accounts", json={"program_id": hyatt, "opened_on": "2020-01-01"}
    ).json()["id"]
    client.post(
        f"/api/v1/accounts/{chase_account}/events",
        json={"kind": "earn", "points": 5_000, "occurred_at": "2026-11-01T00:00:00Z"},
    )
    transfer = client.post(
        "/api/v1/transfers",
        json={
            "from_account_id": chase_account,
            "to_account_id": hyatt_account,
            "points_out": 1_000,
            "points_in": 1_000,
            "occurred_at": "2026-11-02T00:00:00Z",
        },
    )
    assert transfer.status_code == 201, transfer.text

    client.put(f"{RATIOS_URL}/{ratio['id']}", json={"from_units": 3, "to_units": 1})

    events = client.get(f"/api/v1/accounts/{hyatt_account}/events").json()["events"]
    assert [e["points"] for e in events] == [1_000]
