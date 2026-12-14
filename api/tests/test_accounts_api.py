"""The /api/v1/accounts routes, called over HTTP through TestClient."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Account

HYATT = {"name": "World of Hyatt", "kind": "hotel", "currency_name": "points"}
TODAY = datetime.now(UTC).date().isoformat()


def create_program(client: TestClient, **overrides: object) -> int:
    response = client.post("/api/v1/programs", json={**HYATT, **overrides})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create(client: TestClient, program_id: int, **overrides: object) -> dict[str, Any]:
    """POST a valid account; tests override only the fields they are checking."""
    response = client.post("/api/v1/accounts", json={"program_id": program_id, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def close(db: Session, account_id: int) -> None:
    """No close endpoint yet, so set the status on the row directly."""
    saved = db.get(Account, account_id)
    assert saved is not None
    saved.status = "closed"
    db.flush()


def test_create_returns_an_active_account_with_its_id(client: TestClient) -> None:
    program_id = create_program(client)

    account = create(
        client, program_id, member_ref="1234", expires_at="2027-06-30", opened_on="2024-03-15"
    )

    assert account == {
        "id": account["id"],
        "program_id": program_id,
        "member_ref": "1234",
        "status": "active",
        "expires_at": "2027-06-30",
        "opened_on": "2024-03-15",
    }


def test_optional_fields_default_to_null(client: TestClient) -> None:
    account = create(client, create_program(client))

    assert account["member_ref"] is None
    assert account["expires_at"] is None


def test_create_saves_the_row(client: TestClient, db: Session) -> None:
    account = create(client, create_program(client), member_ref="1234")

    saved = db.get(Account, account["id"])

    assert saved is not None
    assert saved.member_ref == "1234"


def test_unknown_program_is_unprocessable(client: TestClient) -> None:
    response = client.post("/api/v1/accounts", json={"program_id": 999999})

    assert response.status_code == 422
    assert response.json()["detail"] == "Program 999999 not found."


def test_failed_create_leaves_the_session_usable(client: TestClient) -> None:
    program_id = create_program(client)
    client.post("/api/v1/accounts", json={"program_id": 999999})

    # The route rolled back, so the next request on the same session still works.
    create(client, program_id)


def test_member_ref_longer_than_4_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.post(
        "/api/v1/accounts", json={"program_id": create_program(client), "member_ref": "12345"}
    )

    assert response.status_code == 422
    # Pydantic's error shape, a list of field errors, not the route's string detail.
    assert response.json()["detail"][0]["loc"] == ["body", "member_ref"]


def test_opened_on_defaults_to_today(client: TestClient) -> None:
    account = create(client, create_program(client))

    assert account["opened_on"] == TODAY


def test_opened_on_can_be_backfilled(client: TestClient) -> None:
    account = create(client, create_program(client), opened_on="1970-01-01")

    assert account["opened_on"] == "1970-01-01"


def test_opened_on_today_is_accepted(client: TestClient) -> None:
    account = create(client, create_program(client), opened_on=TODAY)

    assert account["opened_on"] == TODAY


def test_opened_on_tomorrow_in_utc_is_accepted(client: TestClient) -> None:
    # Already today east of UTC, so the same day of slack as occurred_at.
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()

    account = create(client, create_program(client), opened_on=tomorrow)

    assert account["opened_on"] == tomorrow


def test_opened_on_past_tomorrow_in_utc_is_unprocessable(client: TestClient) -> None:
    too_late = (datetime.now(UTC) + timedelta(days=2)).date().isoformat()

    response = client.post(
        "/api/v1/accounts", json={"program_id": create_program(client), "opened_on": too_late}
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "opened_on"]


def test_opened_on_before_1970_is_unprocessable(client: TestClient) -> None:
    response = client.post(
        "/api/v1/accounts", json={"program_id": create_program(client), "opened_on": "1969-12-31"}
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "opened_on"]


def test_status_in_the_body_is_ignored(client: TestClient) -> None:
    account = create(client, create_program(client), status="closed")

    assert account["status"] == "active"


def test_second_active_account_in_the_same_program_is_a_conflict(client: TestClient) -> None:
    program_id = create_program(client)
    create(client, program_id)

    response = client.post("/api/v1/accounts", json={"program_id": program_id})

    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Program {program_id} already has an open account. Close it first to add a new one."
    )


def test_conflict_leaves_the_session_usable(client: TestClient) -> None:
    program_id = create_program(client)
    create(client, program_id)
    client.post("/api/v1/accounts", json={"program_id": program_id})

    # The route rolled back, so the next request on the same session still works.
    create(client, create_program(client, name="Marriott Bonvoy"))


def test_new_account_is_allowed_once_the_active_one_is_closed(
    client: TestClient, db: Session
) -> None:
    program_id = create_program(client)
    old = create(client, program_id)
    close(db, old["id"])

    rejoined = create(client, program_id)

    assert rejoined["id"] != old["id"]
    assert rejoined["status"] == "active"


def test_rejoined_account_starts_at_zero_while_the_closed_one_keeps_its_points(
    client: TestClient, db: Session
) -> None:
    program_id = create_program(client)
    old = create(client, program_id, opened_on="2024-03-15")
    earned = client.post(
        f"/api/v1/accounts/{old['id']}/events",
        json={"kind": "earn", "points": 12_000, "occurred_at": "2026-11-01T00:00:00Z"},
    )
    assert earned.status_code == 201, earned.text
    close(db, old["id"])
    rejoined = create(client, program_id)

    balances = client.get("/api/v1/balances").json()["accounts"]

    points = {(a["account_id"], a["status"]): a["points"] for a in balances}
    assert points == {(old["id"], "closed"): 12_000, (rejoined["id"], "active"): 0}


def test_active_accounts_in_different_programs_are_allowed(client: TestClient) -> None:
    hyatt = create_program(client)
    marriott = create_program(client, name="Marriott Bonvoy")
    create(client, hyatt)

    account = create(client, marriott)

    assert account["program_id"] == marriott


def test_list_with_no_accounts_is_empty(client: TestClient) -> None:
    response = client.get("/api/v1/accounts")

    assert response.status_code == 200
    assert response.json() == []


def test_list_returns_every_account_by_id_with_its_full_shape(
    client: TestClient, db: Session
) -> None:
    program_id = create_program(client)
    other_program_id = create_program(client, name="Marriott Bonvoy")
    first = create(client, program_id, expires_at="2027-06-30", opened_on="2024-03-15")
    second = create(client, other_program_id)
    # An UPDATE writes a new row version at the end of the table, so without ORDER BY
    # Postgres would now return the first account last.
    saved = db.get(Account, first["id"])
    assert saved is not None
    saved.member_ref = "1234"
    db.flush()

    response = client.get("/api/v1/accounts")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": first["id"],
            "program_id": program_id,
            "member_ref": "1234",
            "status": "active",
            "expires_at": "2027-06-30",
            "opened_on": "2024-03-15",
        },
        {
            "id": second["id"],
            "program_id": other_program_id,
            "member_ref": None,
            "status": "active",
            "expires_at": None,
            "opened_on": TODAY,
        },
    ]


def test_list_includes_closed_accounts_with_their_status(
    client: TestClient, db: Session
) -> None:
    account = create(client, create_program(client))
    close(db, account["id"])

    response = client.get("/api/v1/accounts")

    assert [(a["id"], a["status"]) for a in response.json()] == [(account["id"], "closed")]


def test_get_returns_the_account_with_its_full_shape(client: TestClient) -> None:
    program_id = create_program(client)
    account = create(
        client, program_id, member_ref="1234", expires_at="2027-06-30", opened_on="2024-03-15"
    )

    response = client.get(f"/api/v1/accounts/{account['id']}")

    assert response.status_code == 200
    assert response.json() == {
        "id": account["id"],
        "program_id": program_id,
        "member_ref": "1234",
        "status": "active",
        "expires_at": "2027-06-30",
        "opened_on": "2024-03-15",
    }


def test_get_unknown_account_is_not_found(client: TestClient) -> None:
    response = client.get("/api/v1/accounts/999999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Account 999999 not found."


def test_get_non_integer_id_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.get("/api/v1/accounts/abc")

    assert response.status_code == 422
    # Pydantic's error shape for the path parameter, not the route's 404 string.
    assert response.json()["detail"][0]["loc"] == ["path", "account_id"]


def test_get_id_past_bigint_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.get(f"/api/v1/accounts/{2**63}")

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["path", "account_id"]


def test_get_id_below_1_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.get("/api/v1/accounts/0")

    assert response.status_code == 422
