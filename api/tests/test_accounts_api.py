"""The /accounts routes, called over HTTP through TestClient."""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Account

HYATT = {"name": "World of Hyatt", "kind": "hotel", "currency_name": "points"}


def create_program(client: TestClient) -> int:
    response = client.post("/programs", json=HYATT)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create(client: TestClient, program_id: int, **overrides: object) -> dict[str, Any]:
    """POST a valid account; tests override only the fields they are checking."""
    response = client.post("/accounts", json={"program_id": program_id, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def test_create_returns_an_active_account_with_its_id(client: TestClient) -> None:
    program_id = create_program(client)

    account = create(client, program_id, member_ref="1234", expires_at="2027-06-30")

    assert account == {
        "id": account["id"],
        "program_id": program_id,
        "member_ref": "1234",
        "status": "active",
        "expires_at": "2027-06-30",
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
    response = client.post("/accounts", json={"program_id": 999999})

    assert response.status_code == 422
    assert response.json()["detail"] == "Program 999999 not found."


def test_failed_create_leaves_the_session_usable(client: TestClient) -> None:
    program_id = create_program(client)
    client.post("/accounts", json={"program_id": 999999})

    # The route rolled back, so the next request on the same session still works.
    create(client, program_id)


def test_member_ref_longer_than_4_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.post(
        "/accounts", json={"program_id": create_program(client), "member_ref": "12345"}
    )

    assert response.status_code == 422
    # Pydantic's error shape, a list of field errors, not the route's string detail.
    assert response.json()["detail"][0]["loc"] == ["body", "member_ref"]


def test_status_in_the_body_is_ignored(client: TestClient) -> None:
    account = create(client, create_program(client), status="closed")

    assert account["status"] == "active"
