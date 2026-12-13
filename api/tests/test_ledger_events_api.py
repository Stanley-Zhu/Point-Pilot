"""The /api/v1/accounts/{account_id}/events routes, called over HTTP through TestClient."""

import base64
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, LedgerEvent

HYATT = {"name": "World of Hyatt", "kind": "hotel", "currency_name": "points"}
OPENED_ON = "2020-01-01"
OCCURRED_AT = "2026-11-01T09:30:00Z"


def create_account(
    client: TestClient, opened_on: str = OPENED_ON, **program_overrides: object
) -> int:
    program = client.post("/api/v1/programs", json={**HYATT, **program_overrides})
    assert program.status_code == 201, program.text
    # Opened well before OCCURRED_AT by default, so only the opened_on tests run into it.
    account = client.post(
        "/api/v1/accounts", json={"program_id": program.json()["id"], "opened_on": opened_on}
    )
    assert account.status_code == 201, account.text
    return account.json()["id"]


def events_url(account_id: int) -> str:
    return f"/api/v1/accounts/{account_id}/events"


def reversal_url(account_id: int, event_id: int) -> str:
    return f"{events_url(account_id)}/{event_id}/reversal"


def create_event(
    client: TestClient, account_id: int, kind: str = "earn", points: int = 5_000, **overrides: object
) -> dict[str, Any]:
    """POST a valid event; tests override only the fields they are checking."""
    body = {"kind": kind, "points": points, "occurred_at": OCCURRED_AT, **overrides}
    response = client.post(events_url(account_id), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def reverse(client: TestClient, account_id: int, event_id: int) -> list[dict[str, Any]]:
    response = client.post(reversal_url(account_id, event_id))
    assert response.status_code == 201, response.text
    return response.json()["reversals"]


def add_transfer(
    db: Session, from_id: int, to_id: int, points: int, in_points: int | None = None
) -> tuple[LedgerEvent, LedgerEvent]:
    """Both legs, out then in. The API can't record transfers yet, so write them directly."""
    group = uuid.uuid4()
    fields = {"occurred_at": datetime.now(UTC), "source": "manual", "transfer_group_id": group}
    out_leg = LedgerEvent(account_id=from_id, kind="transfer_out", points=-points, **fields)
    in_leg = LedgerEvent(account_id=to_id, kind="transfer_in", points=in_points or points, **fields)
    db.add_all([out_leg, in_leg])
    # Committed (to the test's savepoint), so a route's rollback can't take the legs with it.
    db.commit()
    return out_leg, in_leg


def reverse_directly(db: Session, event: LedgerEvent) -> None:
    """Reverse one leg alone, as only a direct insert could, leaving its transfer half undone."""
    db.add(
        LedgerEvent(
            account_id=event.account_id,
            kind="reversal",
            points=-event.points,
            occurred_at=datetime.now(UTC),
            source="manual",
            reverses_event_id=event.id,
        )
    )
    db.commit()


def reversal_count(db: Session) -> int:
    return db.scalar(select(func.count()).where(LedgerEvent.kind == "reversal")) or 0


def points_of(client: TestClient, account_id: int) -> int:
    balances = client.get("/api/v1/balances").json()["accounts"]
    return next(a["points"] for a in balances if a["account_id"] == account_id)


def test_create_returns_a_manual_event_with_every_column(client: TestClient) -> None:
    account_id = create_account(client)

    event = create_event(client, account_id, "earn", 5_000, note="Welcome bonus")

    assert event == {
        "id": event["id"],
        "account_id": account_id,
        "kind": "earn",
        "points": 5_000,
        "occurred_at": "2026-11-01T09:30:00Z",
        "recorded_at": event["recorded_at"],
        "source": "manual",
        "external_ref": None,
        "note": "Welcome bonus",
        "transfer_group_id": None,
        "reverses_event_id": None,
        "snapshot_id": None,
    }


def test_note_defaults_to_null(client: TestClient) -> None:
    event = create_event(client, create_account(client))

    assert event["note"] is None


def test_create_saves_the_row(client: TestClient, db: Session) -> None:
    event = create_event(client, create_account(client), "burn", -1_200)

    saved = db.get(LedgerEvent, event["id"])

    assert saved is not None
    assert (saved.kind, saved.points, saved.source) == ("burn", -1_200, "manual")


@pytest.mark.parametrize(
    ("kind", "points"),
    [("earn", 100), ("burn", -100), ("expire", -100), ("adjust", 100), ("adjust", -100)],
)
def test_each_manual_kind_is_accepted_with_a_matching_sign(
    client: TestClient, kind: str, points: int
) -> None:
    event = create_event(client, create_account(client), kind, points)

    assert (event["kind"], event["points"]) == (kind, points)


@pytest.mark.parametrize(
    ("kind", "points"),
    [("earn", -100), ("earn", 0), ("burn", 100), ("burn", 0), ("expire", 100), ("adjust", 0)],
)
def test_points_with_the_wrong_sign_for_the_kind_are_unprocessable(
    client: TestClient, kind: str, points: int
) -> None:
    body = {"kind": kind, "points": points, "occurred_at": OCCURRED_AT}

    response = client.post(events_url(create_account(client)), json=body)

    assert response.status_code == 422
    # Pydantic's error shape from the schema check, not a database error.
    assert "points must" in response.json()["detail"][0]["msg"]


@pytest.mark.parametrize("kind", ["reversal", "transfer_in", "transfer_out", "bogus"])
def test_kinds_other_than_the_manual_four_are_unprocessable(client: TestClient, kind: str) -> None:
    body = {"kind": kind, "points": 100, "occurred_at": OCCURRED_AT}

    response = client.post(events_url(create_account(client)), json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "kind"]


@pytest.mark.parametrize(("kind", "points"), [("earn", 10**12), ("burn", -(10**12))])
def test_points_at_the_limit_are_accepted(client: TestClient, kind: str, points: int) -> None:
    event = create_event(client, create_account(client), kind, points)

    assert event["points"] == points


@pytest.mark.parametrize(("kind", "points"), [("earn", 10**12 + 1), ("burn", -(10**12) - 1)])
def test_points_past_the_limit_are_unprocessable(client: TestClient, kind: str, points: int) -> None:
    body = {"kind": kind, "points": points, "occurred_at": OCCURRED_AT}

    response = client.post(events_url(create_account(client)), json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "points"]


@pytest.mark.parametrize(
    "occurred_at",
    [
        "1969-12-31T23:59:59Z",
        # 1970-01-01T00:30 local is still 1969 in UTC.
        "1970-01-01T00:30:00+01:00",
        # Year 1 BC in UTC, which psycopg can't read back.
        "0001-01-01T00:30:00+01:00",
        # Year 10000 in UTC, which psycopg can't read back.
        "9999-12-31T23:00:00-05:00",
    ],
)
def test_occurred_at_outside_the_allowed_window_is_unprocessable(
    client: TestClient, occurred_at: str
) -> None:
    body = {"kind": "earn", "points": 100, "occurred_at": occurred_at}

    response = client.post(events_url(create_account(client)), json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "occurred_at"]


def test_occurred_at_just_past_a_day_ahead_is_unprocessable(client: TestClient) -> None:
    too_late = (datetime.now(UTC) + timedelta(days=1, minutes=5)).isoformat()
    body = {"kind": "earn", "points": 100, "occurred_at": too_late}

    response = client.post(events_url(create_account(client)), json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "occurred_at"]


def test_occurred_at_at_the_earliest_bound_is_accepted(client: TestClient) -> None:
    account_id = create_account(client, opened_on="1970-01-01")

    event = create_event(client, account_id, occurred_at="1970-01-01T00:00:00Z")

    assert event["occurred_at"] == "1970-01-01T00:00:00Z"


def test_occurred_at_within_a_day_ahead_is_accepted(client: TestClient) -> None:
    soon = (datetime.now(UTC) + timedelta(hours=23)).isoformat()

    event = create_event(client, create_account(client), occurred_at=soon)

    assert event["kind"] == "earn"


def test_occurred_at_without_a_time_zone_is_unprocessable(client: TestClient) -> None:
    body = {"kind": "earn", "points": 100, "occurred_at": "2026-11-01T09:30:00"}

    response = client.post(events_url(create_account(client)), json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "occurred_at"]


def test_occurred_at_before_the_accounts_opened_on_is_unprocessable(client: TestClient) -> None:
    account_id = create_account(client, opened_on="2026-06-01")
    body = {"kind": "earn", "points": 100, "occurred_at": "2026-05-31T09:59:59Z"}

    response = client.post(events_url(account_id), json=body)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"occurred_at must not be before account {account_id}'s opened_on, 2026-06-01."
    )


def test_occurred_at_at_the_start_of_opened_on_in_utc_is_accepted(client: TestClient) -> None:
    account_id = create_account(client, opened_on="2026-06-01")

    event = create_event(client, account_id, occurred_at="2026-06-01T00:00:00Z")

    assert event["occurred_at"] == "2026-06-01T00:00:00Z"


def test_opened_on_starts_at_midnight_in_utc_plus_14(client: TestClient) -> None:
    account_id = create_account(client, opened_on="2026-06-01")

    # The first instant of 2026-06-01 anywhere: 2026-05-31T10:00Z.
    event = create_event(client, account_id, occurred_at="2026-06-01T00:00:00+14:00")

    assert event["occurred_at"] == "2026-05-31T10:00:00Z"


def test_occurred_at_before_midnight_in_utc_plus_14_is_unprocessable(client: TestClient) -> None:
    account_id = create_account(client, opened_on="2026-06-01")
    # Still 2026-05-31 even in the earliest time zone.
    body = {"kind": "earn", "points": 100, "occurred_at": "2026-05-31T23:59:59+14:00"}

    response = client.post(events_url(account_id), json=body)

    assert response.status_code == 422


def test_rejected_occurred_at_saves_nothing(client: TestClient) -> None:
    account_id = create_account(client, opened_on="2026-06-01")
    client.post(
        events_url(account_id),
        json={"kind": "earn", "points": 100, "occurred_at": "2026-05-01T00:00:00Z"},
    )

    response = client.get(events_url(account_id))

    assert response.json()["events"] == []


def test_source_and_external_ref_in_the_body_are_ignored(client: TestClient) -> None:
    event = create_event(client, create_account(client), source="email", external_ref="msg-1")

    assert (event["source"], event["external_ref"]) == ("manual", None)


def test_create_on_unknown_account_is_not_found(client: TestClient) -> None:
    response = client.post(
        events_url(999999), json={"kind": "earn", "points": 100, "occurred_at": OCCURRED_AT}
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Account 999999 not found."


def test_failed_create_leaves_the_session_usable(client: TestClient) -> None:
    account_id = create_account(client)
    client.post(events_url(999999), json={"kind": "earn", "points": 100, "occurred_at": OCCURRED_AT})

    # The route rolled back, so the next request on the same session still works.
    create_event(client, account_id)


def test_create_on_a_closed_account_is_allowed(client: TestClient, db: Session) -> None:
    account_id = create_account(client)
    account = db.get(Account, account_id)
    assert account is not None
    account.status = "closed"
    db.flush()

    event = create_event(client, account_id, "expire", -800)

    assert event["account_id"] == account_id


def test_recorded_events_are_summed_into_the_balance(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, "earn", 5_000)
    create_event(client, account_id, "burn", -1_200)
    create_event(client, account_id, "adjust", 50)

    points = points_of(client, account_id)

    assert points == 3_850


def test_list_for_an_account_with_no_events_is_an_empty_page(client: TestClient) -> None:
    response = client.get(events_url(create_account(client)))

    assert response.status_code == 200
    assert response.json() == {"events": [], "next_cursor": None}


def test_list_is_newest_occurred_at_first(client: TestClient) -> None:
    account_id = create_account(client)
    older = create_event(client, account_id, occurred_at="2026-10-01T00:00:00Z")
    newer = create_event(client, account_id, occurred_at="2026-12-01T00:00:00Z")
    middle = create_event(client, account_id, occurred_at="2026-11-01T00:00:00Z")

    response = client.get(events_url(account_id))

    assert [e["id"] for e in response.json()["events"]] == [newer["id"], middle["id"], older["id"]]


def test_list_breaks_occurred_at_ties_by_newest_id(client: TestClient) -> None:
    account_id = create_account(client)
    first = create_event(client, account_id)
    second = create_event(client, account_id)

    response = client.get(events_url(account_id))

    assert [e["id"] for e in response.json()["events"]] == [second["id"], first["id"]]


def test_list_only_returns_that_accounts_events(client: TestClient) -> None:
    hyatt = create_account(client)
    marriott = create_account(client, name="Marriott Bonvoy")
    create_event(client, hyatt)
    marriott_event = create_event(client, marriott)

    response = client.get(events_url(marriott))

    assert response.json()["events"] == [marriott_event]


def create_events(client: TestClient, account_id: int, count: int) -> list[int]:
    """count events a minute apart; returns their ids newest first, the order the list uses."""
    ids = [
        create_event(client, account_id, occurred_at=f"2026-11-01T09:{minute:02d}:00Z")["id"]
        for minute in range(count)
    ]
    return ids[::-1]


def list_page(client: TestClient, account_id: int, **params: object) -> dict[str, Any]:
    response = client.get(events_url(account_id), params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_list_returns_25_events_by_default(client: TestClient) -> None:
    account_id = create_account(client)
    ids = create_events(client, account_id, 26)

    page = list_page(client, account_id)

    assert [e["id"] for e in page["events"]] == ids[:25]
    assert page["next_cursor"] is not None


def test_list_returns_the_requested_limit(client: TestClient) -> None:
    account_id = create_account(client)
    ids = create_events(client, account_id, 5)

    page = list_page(client, account_id, limit=2)

    assert [e["id"] for e in page["events"]] == ids[:2]


def test_list_accepts_a_limit_of_100(client: TestClient) -> None:
    account_id = create_account(client)
    ids = create_events(client, account_id, 3)

    page = list_page(client, account_id, limit=100)

    assert [e["id"] for e in page["events"]] == ids


@pytest.mark.parametrize("limit", [0, 101])
def test_list_limit_outside_1_to_100_is_unprocessable(client: TestClient, limit: int) -> None:
    response = client.get(events_url(create_account(client)), params={"limit": limit})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "limit"]


def test_walking_the_pages_returns_every_event_once_in_order(client: TestClient) -> None:
    account_id = create_account(client)
    ids = create_events(client, account_id, 6)
    # Same occurred_at as the oldest, so the second page ends inside a tie broken by id.
    tied = create_event(client, account_id, occurred_at="2026-11-01T09:00:00Z")["id"]
    expected = ids[:-1] + [tied, ids[-1]]
    seen: list[int] = []
    cursor = None

    while True:
        params: dict[str, object] = {"limit": 3}
        if cursor is not None:
            params["cursor"] = cursor
        page = list_page(client, account_id, **params)
        seen += [e["id"] for e in page["events"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == expected


def test_last_page_has_a_null_next_cursor(client: TestClient) -> None:
    account_id = create_account(client)
    ids = create_events(client, account_id, 3)
    first = list_page(client, account_id, limit=2)

    last = list_page(client, account_id, limit=2, cursor=first["next_cursor"])

    assert [e["id"] for e in last["events"]] == ids[2:]
    assert last["next_cursor"] is None


def test_a_full_last_page_has_a_null_next_cursor(client: TestClient) -> None:
    account_id = create_account(client)
    create_events(client, account_id, 2)

    page = list_page(client, account_id, limit=2)

    assert page["next_cursor"] is None


def test_events_added_after_the_first_page_do_not_shift_the_next(client: TestClient) -> None:
    account_id = create_account(client)
    ids = create_events(client, account_id, 4)
    first = list_page(client, account_id, limit=2)
    create_event(client, account_id, occurred_at="2026-11-02T00:00:00Z")

    second = list_page(client, account_id, limit=2, cursor=first["next_cursor"])

    assert [e["id"] for e in second["events"]] == ids[2:]


def test_malformed_cursor_that_is_not_base64_is_unprocessable(client: TestClient) -> None:
    response = client.get(events_url(create_account(client)), params={"cursor": "not base64!"})

    assert response.status_code == 422
    assert response.json()["detail"] == "cursor is not valid."


@pytest.mark.parametrize(
    "decoded",
    [
        "no-separator",
        "not-a-date|1",
        "2026-11-01T09:00:00|1",  # no time zone
        "2026-11-01T09:00:00+00:00|0",
        f"2026-11-01T09:00:00+00:00|{2**63}",
    ],
)
def test_malformed_cursor_contents_are_unprocessable(client: TestClient, decoded: str) -> None:
    cursor = base64.urlsafe_b64encode(decoded.encode()).decode()

    response = client.get(events_url(create_account(client)), params={"cursor": cursor})

    assert response.status_code == 422
    assert response.json()["detail"] == "cursor is not valid."


def test_list_for_unknown_account_is_not_found(client: TestClient) -> None:
    response = client.get(events_url(999999))

    assert response.status_code == 404
    assert response.json()["detail"] == "Account 999999 not found."


def test_list_account_id_past_bigint_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.get(events_url(2**63))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["path", "account_id"]


def test_reversal_writes_the_opposite_event_pointing_at_the_original(client: TestClient) -> None:
    account_id = create_account(client)
    original = create_event(client, account_id, "earn", 5_000, note="Typo")

    [reversal] = reverse(client, account_id, original["id"])

    assert reversal == {
        "id": reversal["id"],
        "account_id": account_id,
        "kind": "reversal",
        "points": -5_000,
        "occurred_at": reversal["occurred_at"],
        "recorded_at": reversal["recorded_at"],
        "source": "manual",
        "external_ref": None,
        "note": None,
        "transfer_group_id": None,
        "reverses_event_id": original["id"],
        "snapshot_id": None,
    }


def test_reversal_occurs_now(client: TestClient) -> None:
    account_id = create_account(client)
    original = create_event(client, account_id)
    before = datetime.now(UTC)

    [reversal] = reverse(client, account_id, original["id"])

    # Database time in the test transaction, which started a little before `before`.
    occurred_at = datetime.fromisoformat(reversal["occurred_at"])
    assert abs((occurred_at - before).total_seconds()) < 60


def test_reversal_of_a_negative_event_is_positive(client: TestClient) -> None:
    account_id = create_account(client)
    original = create_event(client, account_id, "burn", -1_200)

    [reversal] = reverse(client, account_id, original["id"])

    assert reversal["points"] == 1_200


def test_reversal_leaves_the_original_event_unchanged(client: TestClient) -> None:
    account_id = create_account(client)
    original = create_event(client, account_id)
    reverse(client, account_id, original["id"])

    events = client.get(events_url(account_id)).json()["events"]

    assert original in events


def test_reversal_cancels_the_event_in_the_balance(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, "earn", 5_000)
    mistake = create_event(client, account_id, "burn", -999)
    reverse(client, account_id, mistake["id"])

    points = points_of(client, account_id)

    assert points == 5_000


def test_reversing_the_same_event_twice_is_a_conflict(client: TestClient) -> None:
    account_id = create_account(client)
    original = create_event(client, account_id)
    reverse(client, account_id, original["id"])

    response = client.post(reversal_url(account_id, original["id"]))

    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Event {original['id']}, or another event in its operation, has already been reversed."
    )


def test_reversal_conflict_leaves_the_session_usable(client: TestClient) -> None:
    account_id = create_account(client)
    original = create_event(client, account_id)
    reverse(client, account_id, original["id"])
    client.post(reversal_url(account_id, original["id"]))

    # The route rolled back, so the next request on the same session still works.
    create_event(client, account_id)


def test_reversing_a_reversal_is_unprocessable(client: TestClient) -> None:
    account_id = create_account(client)
    [reversal] = reverse(client, account_id, create_event(client, account_id)["id"])

    response = client.post(reversal_url(account_id, reversal["id"]))

    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"Event {reversal['id']} is a reversal; undoing a reversal is not supported."
    )


@pytest.mark.parametrize("leg", [0, 1], ids=["from the out leg", "from the in leg"])
def test_undoing_a_transfer_reverses_both_legs(client: TestClient, db: Session, leg: int) -> None:
    chase = create_account(client, name="Chase Ultimate Rewards", kind="bank")
    hyatt = create_account(client)
    out_leg, in_leg = add_transfer(db, chase, hyatt, 2_000)
    target = (out_leg, in_leg)[leg]

    reversals = reverse(client, target.account_id, target.id)

    assert [(r["account_id"], r["points"], r["reverses_event_id"]) for r in reversals] == [
        (chase, 2_000, out_leg.id),
        (hyatt, -2_000, in_leg.id),
    ]


def test_undoing_a_transfer_restores_both_balances(client: TestClient, db: Session) -> None:
    chase = create_account(client, name="Chase Ultimate Rewards", kind="bank")
    hyatt = create_account(client)
    create_event(client, chase, "earn", 5_000)
    out_leg, _ = add_transfer(db, chase, hyatt, 2_000)
    reverse(client, chase, out_leg.id)

    points = (points_of(client, chase), points_of(client, hyatt))

    assert points == (5_000, 0)


def test_undoing_a_transfer_with_a_leg_already_reversed_is_a_conflict(
    client: TestClient, db: Session
) -> None:
    chase = create_account(client, name="Chase Ultimate Rewards", kind="bank")
    hyatt = create_account(client)
    out_leg, in_leg = add_transfer(db, chase, hyatt, 2_000)
    reverse_directly(db, in_leg)

    response = client.post(reversal_url(chase, out_leg.id))

    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Event {out_leg.id}, or another event in its operation, has already been reversed."
    )


def test_conflict_mid_transfer_writes_no_reversals(client: TestClient, db: Session) -> None:
    chase = create_account(client, name="Chase Ultimate Rewards", kind="bank")
    hyatt = create_account(client)
    out_leg, in_leg = add_transfer(db, chase, hyatt, 2_000)
    reverse_directly(db, in_leg)

    client.post(reversal_url(chase, out_leg.id))

    # Only the direct one: the out leg's reversal was rolled back with the in leg's.
    assert reversal_count(db) == 1


def test_rule_failure_mid_transfer_writes_no_reversals(client: TestClient, db: Session) -> None:
    chase = create_account(client, name="Chase Ultimate Rewards", kind="bank")
    hyatt = create_account(client)
    # An in leg past the points cap, which only a direct insert can write, fails record_event
    # after the out leg's reversal is already in the session.
    out_leg, _ = add_transfer(db, chase, hyatt, 2_000, in_points=2 * 10**12)

    response = client.post(reversal_url(chase, out_leg.id))

    assert response.status_code == 422
    assert reversal_count(db) == 0
    assert db.get(LedgerEvent, out_leg.id) is not None


def test_undo_on_an_account_opening_tomorrow_in_utc_is_allowed(client: TestClient) -> None:
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    account_id = create_account(client, opened_on=tomorrow.isoformat())
    # The first instant the account allows: midnight of opened_on in UTC+14.
    first_allowed = datetime.combine(tomorrow, datetime.min.time(), tzinfo=UTC) - timedelta(hours=14)
    original = create_event(client, account_id, occurred_at=first_allowed.isoformat())

    [reversal] = reverse(client, account_id, original["id"])

    assert datetime.fromisoformat(reversal["occurred_at"]) >= first_allowed


def test_undoing_a_transfer_from_an_account_without_the_leg_is_not_found(
    client: TestClient, db: Session
) -> None:
    chase = create_account(client, name="Chase Ultimate Rewards", kind="bank")
    hyatt = create_account(client)
    out_leg, _ = add_transfer(db, chase, hyatt, 2_000)

    response = client.post(reversal_url(hyatt, out_leg.id))

    assert response.status_code == 404


def test_reversal_on_unknown_account_is_not_found(client: TestClient) -> None:
    response = client.post(reversal_url(999999, 1))

    assert response.status_code == 404
    assert response.json()["detail"] == "Account 999999 not found."


def test_reversal_of_unknown_event_is_not_found(client: TestClient) -> None:
    account_id = create_account(client)

    response = client.post(reversal_url(account_id, 999999))

    assert response.status_code == 404
    assert response.json()["detail"] == f"Event 999999 not found on account {account_id}."


def test_reversal_of_another_accounts_event_is_not_found(client: TestClient) -> None:
    hyatt = create_account(client)
    marriott = create_account(client, name="Marriott Bonvoy")
    marriott_event = create_event(client, marriott)

    response = client.post(reversal_url(hyatt, marriott_event["id"]))

    assert response.status_code == 404
    assert response.json()["detail"] == f"Event {marriott_event['id']} not found on account {hyatt}."


def test_reversal_event_id_past_bigint_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.post(reversal_url(create_account(client), 2**63))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["path", "event_id"]
