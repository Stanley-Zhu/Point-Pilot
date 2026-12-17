"""The review queue over HTTP: requests held behind a snapshot, and the /api/v1/review-items routes
that list and resolve them."""

import base64
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import review_queue
from app.ledger import balance_at, record_event
from app.models import Account, BalanceSnapshot, LedgerEvent, ReviewItem, ReviewResolution

HYATT = {"name": "World of Hyatt", "kind": "hotel", "currency_name": "points"}
CHASE = {"name": "Chase Ultimate Rewards", "kind": "bank", "currency_name": "UR points"}
OPENED_ON = "2020-01-01"
# In date order: funding, the backdated request, an older snapshot, the account's latest
# snapshot, and a time after it.
FUNDED_AT = "2026-10-01T00:00:00Z"
BACKDATED_AT = "2026-11-01T00:00:00Z"
OLDER_AS_OF = "2026-11-15T00:00:00Z"
BETWEEN = "2026-11-20T00:00:00Z"
LATEST_AS_OF = "2026-12-01T00:00:00Z"
AFTER = "2026-12-05T00:00:00Z"
REVIEW_ITEMS_URL = "/api/v1/review-items"


def create_account(client: TestClient, program: dict[str, str] = HYATT) -> int:
    created = client.post("/api/v1/programs", json=program)
    assert created.status_code == 201, created.text
    account = client.post(
        "/api/v1/accounts", json={"program_id": created.json()["id"], "opened_on": OPENED_ON}
    )
    assert account.status_code == 201, account.text
    return account.json()["id"]


def create_pair(client: TestClient, balance: int = 10_000) -> tuple[int, int]:
    """A Chase account funded with `balance` and an empty Hyatt account, with a 1:1 ratio."""
    chase = create_account(client, CHASE)
    hyatt = create_account(client, HYATT)
    balances = client.get("/api/v1/balances").json()["accounts"]
    programs = {a["account_id"]: a["program_id"] for a in balances}
    ratio = {
        "from_program_id": programs[chase],
        "to_program_id": programs[hyatt],
        "from_units": 1,
        "to_units": 1,
    }
    assert client.post("/api/v1/transfer-ratios", json=ratio).status_code == 201
    create_event(client, chase, balance, occurred_at=FUNDED_AT)
    return chase, hyatt


def post_event(
    client: TestClient,
    account_id: int,
    points: int = 1_000,
    kind: str = "earn",
    occurred_at: str = BACKDATED_AT,
    **overrides: object,
) -> Any:
    body = {"kind": kind, "points": points, "occurred_at": occurred_at, **overrides}
    return client.post(f"/api/v1/accounts/{account_id}/events", json=body)


def create_event(
    client: TestClient, account_id: int, points: int = 1_000, **fields: Any
) -> dict[str, Any]:
    response = post_event(client, account_id, points, **fields)
    assert response.status_code == 201, response.text
    return response.json()


def post_snapshot(
    client: TestClient, account_id: int, points: int, balance_as_of: str = LATEST_AS_OF
) -> Any:
    body = {"points": points, "balance_as_of": balance_as_of}
    return client.post(f"/api/v1/accounts/{account_id}/snapshots", json=body)


def create_snapshot(
    client: TestClient, account_id: int, points: int, balance_as_of: str = LATEST_AS_OF
) -> dict[str, Any]:
    response = post_snapshot(client, account_id, points, balance_as_of)
    assert response.status_code == 201, response.text
    return response.json()


def post_transfer(
    client: TestClient,
    from_id: int,
    to_id: int,
    points: int = 2_000,
    occurred_at: str = BACKDATED_AT,
) -> Any:
    body = {
        "from_account_id": from_id,
        "to_account_id": to_id,
        "points_out": points,
        "points_in": points,
        "occurred_at": occurred_at,
    }
    return client.post("/api/v1/transfers", json=body)


def held(response: Any) -> dict[str, Any]:
    """The review item a held request returned."""
    assert response.status_code == 202, response.text
    return response.json()


def resolve(client: TestClient, item_id: int, action: str) -> Any:
    return client.post(f"{REVIEW_ITEMS_URL}/{item_id}/resolution", json={"action": action})


def resolved(client: TestClient, item_id: int, action: str) -> dict[str, Any]:
    response = resolve(client, item_id, action)
    assert response.status_code == 201, response.text
    return response.json()


def get_item(client: TestClient, item_id: int) -> dict[str, Any]:
    response = client.get(f"{REVIEW_ITEMS_URL}/{item_id}")
    assert response.status_code == 200, response.text
    return response.json()


def list_page(client: TestClient, **params: str | int) -> dict[str, Any]:
    response = client.get(REVIEW_ITEMS_URL, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def reverse(client: TestClient, account_id: int, event_id: int) -> Any:
    return client.post(f"/api/v1/accounts/{account_id}/events/{event_id}/reversal")


def points_of(client: TestClient, account_id: int) -> int:
    balances = client.get("/api/v1/balances").json()["accounts"]
    return next(a["points"] for a in balances if a["account_id"] == account_id)


def balance_on(db: Session, account_id: int, as_of: str) -> int:
    """The ledger balance as of a time, by the same rule snapshots reconcile with."""
    return balance_at(db, db.get_one(Account, account_id), datetime.fromisoformat(as_of))


def ledger_count(db: Session) -> tuple[int, int]:
    """(events, snapshots), so a test can check a held request wrote neither."""
    events = db.scalar(select(func.count()).select_from(LedgerEvent)) or 0
    snapshots = db.scalar(select(func.count()).select_from(BalanceSnapshot)) or 0
    return events, snapshots


def summary(events: list[dict[str, Any]]) -> list[tuple[int, str, int, str]]:
    return [(e["account_id"], e["kind"], e["points"], e["occurred_at"]) for e in events]


def account_with_latest_snapshot(client: TestClient, points: int = 5_000) -> int:
    """An account funded with `points` and a snapshot that agrees with it, as of LATEST_AS_OF."""
    account_id = create_account(client)
    create_event(client, account_id, points, occurred_at=FUNDED_AT)
    create_snapshot(client, account_id, points)
    return account_id


# Holding events


def test_event_before_the_latest_snapshot_is_held_for_review(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)

    response = post_event(client, account_id, 1_000, occurred_at=BACKDATED_AT, note="Late post")

    item = held(response)
    assert (item["kind"], item["status"]) == ("event", "pending")
    assert item["request"] == {
        "kind": "earn",
        "points": 1_000,
        "occurred_at": BACKDATED_AT,
        "source": "manual",
        "note": "Late post",
    }


def test_event_at_exactly_the_latest_snapshot_is_held(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)

    response = post_event(client, account_id, occurred_at=LATEST_AS_OF)

    assert response.status_code == 202, response.text


def test_event_after_the_latest_snapshot_is_recorded(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)

    response = post_event(client, account_id, occurred_at=AFTER)

    assert response.status_code == 201, response.text


def test_event_on_an_account_with_no_snapshots_is_recorded(client: TestClient) -> None:
    account_id = create_account(client)

    response = post_event(client, account_id, occurred_at=FUNDED_AT)

    assert response.status_code == 201, response.text


def test_another_accounts_snapshot_does_not_hold_an_event(client: TestClient) -> None:
    account_with_latest_snapshot(client)
    chase = create_account(client, CHASE)

    response = post_event(client, chase, occurred_at=BACKDATED_AT)

    assert response.status_code == 201, response.text


def test_held_event_writes_nothing_to_the_ledger(client: TestClient, db: Session) -> None:
    account_id = account_with_latest_snapshot(client)
    before = ledger_count(db)

    held(post_event(client, account_id))

    assert ledger_count(db) == before
    assert points_of(client, account_id) == 5_000


def test_backdated_event_that_breaks_a_rule_is_rejected_not_held(
    client: TestClient, db: Session
) -> None:
    account_id = account_with_latest_snapshot(client)

    response = post_event(client, account_id, -1_000, kind="earn")

    assert response.status_code == 422
    assert db.scalar(select(func.count()).select_from(ReviewItem)) == 0


def test_held_event_names_the_snapshot_it_conflicts_with(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)
    snapshot = client.get(f"/api/v1/accounts/{account_id}/snapshots").json()["snapshots"][0]

    item = held(post_event(client, account_id))

    assert item["conflicts"] == [
        {
            "account_id": account_id,
            "snapshot_id": snapshot["id"],
            "points": 5_000,
            "balance_as_of": LATEST_AS_OF,
        }
    ]


def test_held_event_names_its_account_and_program(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)

    item = held(post_event(client, account_id))

    assert [(a["account_id"], a["program_name"], a["currency_name"]) for a in item["accounts"]] == [
        (account_id, "World of Hyatt", "points")
    ]


def test_undoing_an_event_dated_before_a_snapshot_is_not_held(client: TestClient) -> None:
    account_id = create_account(client)
    earn = create_event(client, account_id, 1_000, occurred_at=FUNDED_AT)
    create_snapshot(client, account_id, 1_000)

    response = reverse(client, account_id, earn["id"])

    assert response.status_code == 201, response.text


# Holding snapshots


def test_held_snapshot_previews_the_gap_adjust_would_close(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)
    latest = client.get(f"/api/v1/accounts/{account_id}/snapshots").json()["snapshots"][0]

    item = held(post_snapshot(client, account_id, 5_300, OLDER_AS_OF))

    assert item["preview"] == {
        "ledger_points": 5_000,
        "gap": 300,
        "next_snapshot_id": latest["id"],
        "next_balance_as_of": LATEST_AS_OF,
    }


def test_older_snapshot_that_breaks_a_rule_is_rejected_not_held(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)

    response = post_snapshot(client, account_id, 100, "2019-06-01T00:00:00Z")

    assert response.status_code == 422


def test_held_snapshot_offers_its_kinds_actions(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)

    item = held(post_snapshot(client, account_id, 5_300, OLDER_AS_OF))

    assert item["allowed_actions"] == ["adjust", "history", "dismiss"]


# Holding transfers


def test_transfer_before_the_sources_latest_snapshot_is_held(client: TestClient) -> None:
    chase, hyatt = create_pair(client)
    chase_snapshot = create_snapshot(client, chase, 10_000)["snapshot"]

    item = held(post_transfer(client, chase, hyatt))

    assert item["kind"] == "transfer"
    assert [(c["account_id"], c["snapshot_id"]) for c in item["conflicts"]] == [
        (chase, chase_snapshot["id"])
    ]


def test_transfer_before_the_destinations_latest_snapshot_is_held(client: TestClient) -> None:
    chase, hyatt = create_pair(client)
    hyatt_snapshot = create_snapshot(client, hyatt, 0)["snapshot"]

    item = held(post_transfer(client, chase, hyatt))

    assert [(c["account_id"], c["snapshot_id"]) for c in item["conflicts"]] == [
        (hyatt, hyatt_snapshot["id"])
    ]


def test_transfer_behind_both_snapshots_is_one_item_naming_both(
    client: TestClient, db: Session
) -> None:
    chase, hyatt = create_pair(client)
    create_snapshot(client, chase, 10_000)
    create_snapshot(client, hyatt, 0)

    item = held(post_transfer(client, chase, hyatt))

    assert [c["account_id"] for c in item["conflicts"]] == [chase, hyatt]
    assert [a["account_id"] for a in item["accounts"]] == [chase, hyatt]
    assert db.scalar(select(func.count()).select_from(ReviewItem)) == 1


def test_transfer_after_both_snapshots_is_recorded(client: TestClient) -> None:
    chase, hyatt = create_pair(client)
    create_snapshot(client, chase, 10_000)
    create_snapshot(client, hyatt, 0)

    response = post_transfer(client, chase, hyatt, occurred_at=AFTER)

    assert response.status_code == 201, response.text


def test_held_transfer_writes_nothing_to_the_ledger(client: TestClient, db: Session) -> None:
    chase, hyatt = create_pair(client)
    create_snapshot(client, chase, 10_000)
    before = ledger_count(db)

    held(post_transfer(client, chase, hyatt))

    assert ledger_count(db) == before


def test_backdated_transfer_beyond_the_balance_is_rejected_not_held(client: TestClient) -> None:
    chase, hyatt = create_pair(client, balance=1_000)
    create_snapshot(client, chase, 1_000)

    response = post_transfer(client, chase, hyatt, points=2_000)

    assert response.status_code == 422


# Resolving an older snapshot


def held_older_snapshot(client: TestClient, points: int = 5_300) -> tuple[int, dict[str, Any]]:
    """An account at 5,000 with a latest snapshot agreeing, and a held older snapshot of `points`."""
    account_id = account_with_latest_snapshot(client)
    return account_id, held(post_snapshot(client, account_id, points, OLDER_AS_OF))


def test_adjust_writes_the_gap_at_the_old_snapshot_and_takes_it_back_at_the_next(
    client: TestClient,
) -> None:
    account_id, item = held_older_snapshot(client)

    result = resolved(client, item["id"], "adjust")

    assert summary(result["resolution"]["events"]) == [
        (account_id, "adjust", 300, OLDER_AS_OF),
        (account_id, "adjust", -300, LATEST_AS_OF),
    ]


def test_adjust_leaves_the_current_balance_unchanged(client: TestClient) -> None:
    account_id, item = held_older_snapshot(client)

    resolved(client, item["id"], "adjust")

    assert points_of(client, account_id) == 5_000


def test_adjust_corrects_the_balance_between_the_two_snapshots(
    client: TestClient, db: Session
) -> None:
    account_id, item = held_older_snapshot(client)

    resolved(client, item["id"], "adjust")

    assert balance_on(db, account_id, OLDER_AS_OF) == 5_300
    assert balance_on(db, account_id, BETWEEN) == 5_300
    assert balance_on(db, account_id, LATEST_AS_OF) == 5_000


def test_adjust_stores_the_snapshot_with_its_own_adjust(client: TestClient) -> None:
    account_id, item = held_older_snapshot(client)

    result = resolved(client, item["id"], "adjust")

    snapshots = client.get(f"/api/v1/accounts/{account_id}/snapshots").json()["snapshots"]
    stored = next(s for s in snapshots if s["id"] == result["resolution"]["snapshot_id"])
    assert (stored["points"], stored["balance_as_of"]) == (5_300, OLDER_AS_OF)
    assert stored["adjust_event_id"] == result["resolution"]["events"][0]["id"]


def test_adjust_links_both_adjusts_to_the_review_item(client: TestClient) -> None:
    _, item = held_older_snapshot(client)

    result = resolved(client, item["id"], "adjust")

    events = result["resolution"]["events"]
    assert [(e["source"], e["review_item_id"]) for e in events] == [
        ("reconciliation", item["id"]),
        ("reconciliation", item["id"]),
    ]
    assert [e["snapshot_id"] for e in events] == [result["resolution"]["snapshot_id"], None]


def test_adjust_with_no_gap_stores_the_snapshot_and_writes_no_events(client: TestClient) -> None:
    _, item = held_older_snapshot(client, points=5_000)

    result = resolved(client, item["id"], "adjust")

    assert result["resolution"]["events"] == []
    assert result["resolution"]["snapshot_id"] is not None


def test_history_stores_the_snapshot_only(client: TestClient, db: Session) -> None:
    account_id, item = held_older_snapshot(client)
    events_before, snapshots_before = ledger_count(db)

    result = resolved(client, item["id"], "history")

    assert (result["status"], result["resolution"]["events"]) == ("resolved", [])
    assert ledger_count(db) == (events_before, snapshots_before + 1)
    assert points_of(client, account_id) == 5_000


def test_dismissing_a_snapshot_stores_nothing(client: TestClient, db: Session) -> None:
    _, item = held_older_snapshot(client)
    before = ledger_count(db)

    result = resolved(client, item["id"], "dismiss")

    assert result["status"] == "dismissed"
    assert result["resolution"]["snapshot_id"] is None
    assert ledger_count(db) == before


# Resolving a backdated event


def held_counted_event(client: TestClient) -> tuple[int, dict[str, Any]]:
    """An account funded with 5,000 whose latest snapshot reported 6,000 (so it has a +1,000
    reconciliation adjust), and a held earn of 1,000 dated before that snapshot."""
    account_id = create_account(client)
    create_event(client, account_id, 5_000, occurred_at=FUNDED_AT)
    create_snapshot(client, account_id, 6_000)
    return account_id, held(post_event(client, account_id, 1_000, occurred_at=BACKDATED_AT))


def test_missing_records_the_event_as_requested(client: TestClient) -> None:
    account_id, item = held_counted_event(client)

    result = resolved(client, item["id"], "missing")

    assert summary(result["resolution"]["events"]) == [(account_id, "earn", 1_000, BACKDATED_AT)]
    assert result["resolution"]["events"][0]["source"] == "manual"


def test_missing_changes_the_current_balance(client: TestClient) -> None:
    account_id, item = held_counted_event(client)

    resolved(client, item["id"], "missing")

    assert points_of(client, account_id) == 7_000


def test_already_counted_offsets_the_event_at_the_snapshot_that_counted_it(
    client: TestClient,
) -> None:
    account_id, item = held_counted_event(client)

    result = resolved(client, item["id"], "already_counted")

    assert summary(result["resolution"]["events"]) == [
        (account_id, "earn", 1_000, BACKDATED_AT),
        (account_id, "adjust", -1_000, LATEST_AS_OF),
    ]
    assert result["resolution"]["events"][1]["source"] == "reconciliation"


def test_already_counted_leaves_the_current_balance_unchanged(client: TestClient) -> None:
    account_id, item = held_counted_event(client)

    resolved(client, item["id"], "already_counted")

    assert points_of(client, account_id) == 6_000


def test_already_counted_corrects_the_balance_before_the_snapshot(
    client: TestClient, db: Session
) -> None:
    account_id, item = held_counted_event(client)

    resolved(client, item["id"], "already_counted")

    assert balance_on(db, account_id, BETWEEN) == 6_000
    assert balance_on(db, account_id, LATEST_AS_OF) == 6_000


def test_already_counted_offsets_at_the_first_snapshot_after_the_event(client: TestClient) -> None:
    account_id, item = held_counted_event(client)
    # An older snapshot, after the event but before the latest: the first one that counted it.
    older = held(post_snapshot(client, account_id, 6_000, OLDER_AS_OF))
    resolved(client, older["id"], "history")

    result = resolved(client, item["id"], "already_counted")

    assert result["resolution"]["events"][1]["occurred_at"] == OLDER_AS_OF


def test_held_event_previews_the_offset_already_counted_would_write(client: TestClient) -> None:
    account_id, item = held_counted_event(client)

    assert item["preview"]["offsets"] == [
        {
            "account_id": account_id,
            "points": -1_000,
            "occurred_at": LATEST_AS_OF,
            "snapshot_id": item["conflicts"][0]["snapshot_id"],
        }
    ]


def test_dismissing_an_event_writes_nothing(client: TestClient, db: Session) -> None:
    account_id, item = held_counted_event(client)
    before = ledger_count(db)

    result = resolved(client, item["id"], "dismiss")

    assert result["status"] == "dismissed"
    assert ledger_count(db) == before
    assert points_of(client, account_id) == 6_000


def test_missing_is_checked_again_when_resolved(client: TestClient, db: Session) -> None:
    account_id, item = held_counted_event(client)
    # opened_on moved after the event, so the event can no longer be recorded.
    db.get_one(Account, account_id).opened_on = datetime(2026, 11, 10).date()
    db.commit()

    response = resolve(client, item["id"], "missing")

    assert response.status_code == 422
    assert "opened_on" in response.json()["detail"]
    assert get_item(client, item["id"])["status"] == "pending"


# Resolving a backdated transfer


def held_transfer_behind_the_source(client: TestClient) -> tuple[int, int, dict[str, Any]]:
    """Chase funded with 10,000, whose latest snapshot reported 8,000 (the transfer already
    left), and a held 2,000 transfer to an un-snapshotted Hyatt account."""
    chase, hyatt = create_pair(client)
    create_snapshot(client, chase, 8_000)
    return chase, hyatt, held(post_transfer(client, chase, hyatt, 2_000))


def test_missing_transfer_records_both_legs_as_requested(client: TestClient) -> None:
    chase, hyatt, item = held_transfer_behind_the_source(client)

    result = resolved(client, item["id"], "missing")

    events = result["resolution"]["events"]
    assert summary(events) == [
        (chase, "transfer_out", -2_000, BACKDATED_AT),
        (hyatt, "transfer_in", 2_000, BACKDATED_AT),
    ]
    assert events[0]["transfer_group_id"] == events[1]["transfer_group_id"] is not None


def test_missing_transfer_moves_the_points_now(client: TestClient) -> None:
    chase, hyatt, item = held_transfer_behind_the_source(client)

    resolved(client, item["id"], "missing")

    assert (points_of(client, chase), points_of(client, hyatt)) == (6_000, 2_000)


def test_already_counted_transfer_offsets_only_the_leg_a_snapshot_counted(
    client: TestClient,
) -> None:
    chase, hyatt, item = held_transfer_behind_the_source(client)

    result = resolved(client, item["id"], "already_counted")

    assert summary(result["resolution"]["events"])[2:] == [(chase, "adjust", 2_000, LATEST_AS_OF)]
    assert (points_of(client, chase), points_of(client, hyatt)) == (8_000, 2_000)


def test_already_counted_transfer_offsets_both_legs_when_both_were_counted(
    client: TestClient,
) -> None:
    chase, hyatt = create_pair(client)
    create_snapshot(client, chase, 8_000)
    create_snapshot(client, hyatt, 2_000)
    item = held(post_transfer(client, chase, hyatt, 2_000))

    result = resolved(client, item["id"], "already_counted")

    assert summary(result["resolution"]["events"])[2:] == [
        (chase, "adjust", 2_000, LATEST_AS_OF),
        (hyatt, "adjust", -2_000, LATEST_AS_OF),
    ]
    assert (points_of(client, chase), points_of(client, hyatt)) == (8_000, 2_000)


def test_missing_transfer_beyond_the_balance_now_is_unprocessable(client: TestClient) -> None:
    chase, hyatt = create_pair(client)
    create_snapshot(client, chase, 10_000)
    item = held(post_transfer(client, chase, hyatt, 2_000))
    create_event(client, chase, -9_000, kind="burn", occurred_at=AFTER)

    response = resolve(client, item["id"], "missing")

    assert response.status_code == 422
    assert "balance, 1000" in response.json()["detail"]
    assert get_item(client, item["id"])["status"] == "pending"


def test_already_counted_transfer_needs_no_balance_now(client: TestClient) -> None:
    chase, hyatt, item = held_transfer_behind_the_source(client)
    create_event(client, chase, -8_000, kind="burn", occurred_at=AFTER)

    response = resolve(client, item["id"], "already_counted")

    assert response.status_code == 201, response.text


def test_already_counted_transfer_held_by_the_destination_only_needs_the_source_balance(
    client: TestClient,
) -> None:
    chase, hyatt = create_pair(client)
    create_snapshot(client, hyatt, 0)
    item = held(post_transfer(client, chase, hyatt, 8_000))
    create_event(client, chase, -9_000, kind="burn", occurred_at=AFTER)

    response = resolve(client, item["id"], "already_counted")

    assert response.status_code == 422
    assert "balance, 1000" in response.json()["detail"]
    assert get_item(client, item["id"])["status"] == "pending"
    assert points_of(client, chase) == 1_000


def test_transfer_from_an_account_closed_since_is_unprocessable(
    client: TestClient, db: Session
) -> None:
    chase, _, item = held_transfer_behind_the_source(client)
    db.get_one(Account, chase).status = "closed"
    db.commit()

    response = resolve(client, item["id"], "missing")

    assert response.status_code == 422
    assert "must be an active account" in response.json()["detail"]


# Undo


def test_undoing_one_adjust_of_a_resolution_reverses_both(client: TestClient) -> None:
    account_id, item = held_older_snapshot(client)
    events = resolved(client, item["id"], "adjust")["resolution"]["events"]

    response = reverse(client, account_id, events[1]["id"])

    assert response.status_code == 201, response.text
    reversed_ids = [r["reverses_event_id"] for r in response.json()["reversals"]]
    assert reversed_ids == [e["id"] for e in events]


def test_undoing_an_already_counted_event_reverses_its_offset_too(client: TestClient) -> None:
    account_id, item = held_counted_event(client)
    events = resolved(client, item["id"], "already_counted")["resolution"]["events"]

    response = reverse(client, account_id, events[0]["id"])

    reversed_ids = [r["reverses_event_id"] for r in response.json()["reversals"]]
    assert reversed_ids == [e["id"] for e in events]
    assert points_of(client, account_id) == 6_000


def test_undoing_a_transfer_leg_reverses_the_whole_resolution(client: TestClient) -> None:
    chase, hyatt, item = held_transfer_behind_the_source(client)
    events = resolved(client, item["id"], "already_counted")["resolution"]["events"]

    response = reverse(client, hyatt, events[1]["id"])

    reversed_ids = [r["reverses_event_id"] for r in response.json()["reversals"]]
    assert reversed_ids == [e["id"] for e in events]
    assert (points_of(client, chase), points_of(client, hyatt)) == (8_000, 0)


def test_live_resolution_is_not_events_reversed(client: TestClient) -> None:
    _, item = held_counted_event(client)

    result = resolved(client, item["id"], "missing")

    assert result["resolution"]["events_reversed"] is False


# Re-deciding after an undo


def undo(client: TestClient, resolution: dict[str, Any]) -> None:
    """Undo everything the resolution wrote, through its first event's reversal."""
    first = resolution["events"][0]
    response = reverse(client, first["account_id"], first["id"])
    assert response.status_code == 201, response.text


def resolved_then_undone(
    client: TestClient, item: dict[str, Any], action: str = "missing"
) -> dict[str, Any]:
    """Resolve the item, undo what the resolution wrote, and return the resolution."""
    resolution = resolved(client, item["id"], action)["resolution"]
    undo(client, resolution)
    return resolution


def with_one_event_still_in_force(
    client: TestClient, db: Session
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """An event item resolved as already_counted, with only the earn reversed, not its offset.
    Undo reverses a whole resolution, so the API can't get here; it is written directly."""
    account_id, item = held_counted_event(client)
    events = resolved(client, item["id"], "already_counted")["resolution"]["events"]
    record_event(
        db,
        db.get_one(Account, account_id),
        kind="reversal",
        points=-events[0]["points"],
        occurred_at=datetime.fromisoformat(AFTER),
        source="manual",
        reverses_event_id=events[0]["id"],
    )
    db.commit()
    return item, events


def test_undoing_a_resolutions_events_puts_the_item_back_to_pending(client: TestClient) -> None:
    _, item = held_counted_event(client)
    resolved_then_undone(client, item)

    after = get_item(client, item["id"])

    assert (after["status"], after["resolution"]) == ("pending", None)
    assert after["allowed_actions"] == ["missing", "already_counted", "dismiss"]
    assert after["preview"] is not None


def test_reopened_item_keeps_the_undone_resolution_as_previous(client: TestClient) -> None:
    _, item = held_counted_event(client)
    undone = resolved_then_undone(client, item)

    previous = get_item(client, item["id"])["previous_resolutions"]

    assert previous == [{**undone, "events_reversed": True}]


def test_undone_missing_redecided_as_already_counted_keeps_balances_right(
    client: TestClient, db: Session
) -> None:
    account_id, item = held_counted_event(client)
    first = resolved(client, item["id"], "missing")["resolution"]
    assert points_of(client, account_id) == 7_000
    undo(client, first)
    assert points_of(client, account_id) == 6_000

    second = resolved(client, item["id"], "already_counted")

    assert second["status"] == "resolved"
    assert summary(second["resolution"]["events"]) == [
        (account_id, "earn", 1_000, BACKDATED_AT),
        (account_id, "adjust", -1_000, LATEST_AS_OF),
    ]
    assert points_of(client, account_id) == 6_000
    assert balance_on(db, account_id, BETWEEN) == 6_000
    assert [p["action"] for p in second["previous_resolutions"]] == ["missing"]


def test_redecision_events_carry_the_new_resolution(client: TestClient) -> None:
    _, item = held_counted_event(client)
    first = resolved_then_undone(client, item)

    second = resolved(client, item["id"], "already_counted")["resolution"]

    assert second["id"] != first["id"]
    assert {(e["review_item_id"], e["review_resolution_id"]) for e in second["events"]} == {
        (item["id"], second["id"])
    }


def test_undoing_a_redecision_leaves_the_earlier_reversed_events_alone(
    client: TestClient,
) -> None:
    account_id, item = held_counted_event(client)
    resolved_then_undone(client, item)
    second = resolved(client, item["id"], "already_counted")["resolution"]

    response = reverse(client, account_id, second["events"][0]["id"])

    assert response.status_code == 201, response.text
    reversed_ids = [r["reverses_event_id"] for r in response.json()["reversals"]]
    assert reversed_ids == [e["id"] for e in second["events"]]
    assert points_of(client, account_id) == 6_000


def test_item_can_be_redecided_after_every_undo(client: TestClient) -> None:
    _, item = held_counted_event(client)
    resolved_then_undone(client, item, "missing")
    resolved_then_undone(client, item, "already_counted")

    result = resolved(client, item["id"], "dismiss")

    assert (result["status"], result["resolution"]["action"]) == ("dismissed", "dismiss")
    assert [p["action"] for p in result["previous_resolutions"]] == ["missing", "already_counted"]


def test_item_with_an_event_not_undone_stays_resolved(client: TestClient, db: Session) -> None:
    item, _ = with_one_event_still_in_force(client, db)

    after = get_item(client, item["id"])

    assert (after["status"], after["allowed_actions"]) == ("resolved", [])
    assert after["resolution"]["events_reversed"] is False


def test_resolving_with_an_event_not_undone_names_that_event(
    client: TestClient, db: Session
) -> None:
    item, events = with_one_event_still_in_force(client, db)
    offset = events[1]

    response = resolve(client, item["id"], "missing")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Review item {item['id']} has already been resolved. To decide it again, first undo "
        f"event {offset['id']} on account {offset['account_id']} "
        "(undoing one undoes every event of the resolution)."
    )


def test_resolving_an_item_whose_events_are_in_force_names_them_all(client: TestClient) -> None:
    account_id, item = held_counted_event(client)
    events = resolved(client, item["id"], "already_counted")["resolution"]["events"]

    response = resolve(client, item["id"], "missing")

    assert response.status_code == 409
    named = ", ".join(f"event {e['id']} on account {account_id}" for e in events)
    assert f"first undo {named} (undoing one" in response.json()["detail"]


@pytest.mark.parametrize(
    ("make_item", "action", "again"),
    [
        ("event", "dismiss", "missing"),
        ("snapshot", "dismiss", "adjust"),
        ("snapshot", "history", "adjust"),
        ("snapshot with no gap", "adjust", "history"),
    ],
)
def test_resolution_that_wrote_no_events_is_final(
    client: TestClient, make_item: str, action: str, again: str
) -> None:
    if make_item == "event":
        _, item = held_counted_event(client)
    else:
        _, item = held_older_snapshot(client, 5_000 if make_item.endswith("no gap") else 5_300)
    result = resolved(client, item["id"], action)
    assert result["resolution"]["events"] == []

    response = resolve(client, item["id"], again)

    assert response.status_code == 409
    assert get_item(client, item["id"])["status"] == result["status"]


def test_redecided_adjust_reuses_the_stored_snapshot(client: TestClient, db: Session) -> None:
    _, item = held_older_snapshot(client)
    first = resolved_then_undone(client, item, "adjust")
    _, snapshots_before = ledger_count(db)

    second = resolved(client, item["id"], "adjust")["resolution"]

    assert ledger_count(db)[1] == snapshots_before
    assert second["snapshot_id"] == first["snapshot_id"]


def test_redecided_adjust_corrects_history_against_the_stored_snapshot(
    client: TestClient, db: Session
) -> None:
    account_id, item = held_older_snapshot(client)
    resolved_then_undone(client, item, "adjust")

    second = resolved(client, item["id"], "adjust")["resolution"]

    assert summary(second["events"]) == [
        (account_id, "adjust", 300, OLDER_AS_OF),
        (account_id, "adjust", -300, LATEST_AS_OF),
    ]
    assert balance_on(db, account_id, BETWEEN) == 5_300
    assert points_of(client, account_id) == 5_000


def test_redecided_history_writes_nothing_new(client: TestClient, db: Session) -> None:
    account_id, item = held_older_snapshot(client)
    first = resolved_then_undone(client, item, "adjust")
    before = ledger_count(db)

    second = resolved(client, item["id"], "history")

    assert (second["status"], second["resolution"]["events"]) == ("resolved", [])
    assert second["resolution"]["snapshot_id"] == first["snapshot_id"]
    assert ledger_count(db) == before
    assert balance_on(db, account_id, BETWEEN) == 5_000


def stored_snapshot_read(client: TestClient, account_id: int, snapshot_id: int) -> dict[str, Any]:
    snapshots = client.get(f"/api/v1/accounts/{account_id}/snapshots").json()["snapshots"]
    return next(s for s in snapshots if s["id"] == snapshot_id)


def test_redecided_adjust_puts_the_stored_snapshots_adjust_back_in_force(
    client: TestClient,
) -> None:
    account_id, item = held_older_snapshot(client)
    first = resolved_then_undone(client, item, "adjust")

    second = resolved(client, item["id"], "adjust")["resolution"]

    stored = stored_snapshot_read(client, account_id, first["snapshot_id"])
    assert (stored["adjust_reversed"], stored["adjust_event_id"]) == (
        False,
        second["events"][0]["id"],
    )


def test_undoing_a_redecided_adjust_marks_the_stored_snapshots_adjust_reversed_again(
    client: TestClient,
) -> None:
    account_id, item = held_older_snapshot(client)
    first = resolved_then_undone(client, item, "adjust")
    second = resolved_then_undone(client, item, "adjust")

    stored = stored_snapshot_read(client, account_id, first["snapshot_id"])

    assert (stored["adjust_reversed"], stored["adjust_event_id"]) == (
        True,
        second["events"][0]["id"],
    )


def test_redecided_history_leaves_the_stored_snapshots_adjust_reversed(client: TestClient) -> None:
    account_id, item = held_older_snapshot(client)
    first = resolved_then_undone(client, item, "adjust")

    resolved(client, item["id"], "history")

    stored = stored_snapshot_read(client, account_id, first["snapshot_id"])
    assert (stored["adjust_reversed"], stored["adjust_event_id"]) == (
        True,
        first["events"][0]["id"],
    )


def test_redecided_adjust_leaves_the_later_snapshot_unflagged(client: TestClient) -> None:
    account_id, item = held_older_snapshot(client)
    latest = client.get(f"/api/v1/accounts/{account_id}/snapshots").json()["snapshots"][0]
    resolved_then_undone(client, item, "adjust")

    resolved(client, item["id"], "adjust")

    after = stored_snapshot_read(client, account_id, latest["id"])
    assert (after["adjust_event_id"], after["adjust_reversed"]) == (None, False)


def test_undone_missing_transfer_redecided_as_already_counted_keeps_balances_right(
    client: TestClient, db: Session
) -> None:
    chase, hyatt, item = held_transfer_behind_the_source(client)
    first = resolved(client, item["id"], "missing")["resolution"]
    assert (points_of(client, chase), points_of(client, hyatt)) == (6_000, 2_000)
    undo(client, first)
    assert (points_of(client, chase), points_of(client, hyatt)) == (8_000, 0)

    resolved(client, item["id"], "already_counted")

    assert (points_of(client, chase), points_of(client, hyatt)) == (8_000, 2_000)
    assert (balance_on(db, chase, BETWEEN), balance_on(db, hyatt, BETWEEN)) == (8_000, 2_000)


def test_reopened_snapshot_item_no_longer_offers_dismiss(client: TestClient) -> None:
    _, item = held_older_snapshot(client)
    resolved_then_undone(client, item, "adjust")

    after = get_item(client, item["id"])

    assert after["allowed_actions"] == ["adjust", "history"]


def test_reopened_snapshot_item_previews_against_the_stored_snapshot(client: TestClient) -> None:
    _, item = held_older_snapshot(client)
    resolved_then_undone(client, item, "adjust")

    after = get_item(client, item["id"])

    assert (after["preview"]["ledger_points"], after["preview"]["gap"]) == (5_000, 300)


def test_dismissing_a_snapshot_item_after_its_snapshot_was_stored_is_unprocessable(
    client: TestClient,
) -> None:
    _, item = held_older_snapshot(client)
    first = resolved_then_undone(client, item, "adjust")

    response = resolve(client, item["id"], "dismiss")

    assert response.status_code == 422
    assert f"stored snapshot {first['snapshot_id']}" in response.json()["detail"]
    assert get_item(client, item["id"])["status"] == "pending"


def test_second_redecision_racing_the_first_is_a_conflict_by_the_database(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    account_id, item = held_counted_event(client)
    first = resolved_then_undone(client, item)
    resolved(client, item["id"], "already_counted")
    events_before = ledger_count(db)
    # As if this request had read the item's resolutions before the re-decision committed: it
    # supersedes the same undone resolution again, which the database must refuse.
    stale = db.get_one(ReviewResolution, first["id"])
    monkeypatch.setattr(review_queue, "current_resolution", lambda db, item: stale)

    response = resolve(client, item["id"], "missing")

    assert response.status_code == 409
    assert response.json()["detail"] == f"Review item {item['id']} has already been resolved."
    assert ledger_count(db) == events_before
    assert points_of(client, account_id) == 6_000


# Errors


def test_resolving_twice_is_a_conflict(client: TestClient) -> None:
    _, item = held_counted_event(client)
    resolved(client, item["id"], "dismiss")

    response = resolve(client, item["id"], "missing")

    assert response.status_code == 409
    assert response.json()["detail"] == f"Review item {item['id']} has already been dismissed."


def test_second_resolution_racing_the_first_is_a_conflict_by_the_database(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    account_id, item = held_counted_event(client)
    # Dismissed, so the check in resolve would say "dismissed"; the database says "resolved".
    resolved(client, item["id"], "dismiss")
    events_before = ledger_count(db)
    # As if this request had read the item's resolutions before the first one committed: it
    # inserts another first resolution, which the database must refuse.
    monkeypatch.setattr(review_queue, "current_resolution", lambda db, item: None)

    response = resolve(client, item["id"], "missing")

    assert response.status_code == 409
    assert response.json()["detail"] == f"Review item {item['id']} has already been resolved."
    assert ledger_count(db) == events_before
    assert points_of(client, account_id) == 6_000


@pytest.mark.parametrize(
    ("make_item", "action"),
    [("snapshot", "missing"), ("snapshot", "already_counted"), ("event", "adjust"), ("event", "history")],
)
def test_action_that_does_not_fit_the_kind_is_unprocessable(
    client: TestClient, make_item: str, action: str
) -> None:
    if make_item == "snapshot":
        _, item = held_older_snapshot(client)
    else:
        _, item = held_counted_event(client)

    response = resolve(client, item["id"], action)

    assert response.status_code == 422
    assert get_item(client, item["id"])["status"] == "pending"


def test_unknown_action_is_unprocessable(client: TestClient) -> None:
    _, item = held_counted_event(client)

    response = resolve(client, item["id"], "approve")

    assert response.status_code == 422


def test_resolving_an_unknown_item_is_not_found(client: TestClient) -> None:
    response = resolve(client, 999_999, "dismiss")

    assert response.status_code == 404
    assert response.json()["detail"] == "Review item 999999 not found."


def test_reading_an_unknown_item_is_not_found(client: TestClient) -> None:
    response = client.get(f"{REVIEW_ITEMS_URL}/999999")

    assert response.status_code == 404


def test_item_id_past_bigint_is_rejected_before_the_database(client: TestClient) -> None:
    response = client.get(f"{REVIEW_ITEMS_URL}/{2**63}")

    assert response.status_code == 422


# Reading and listing


def test_resolved_item_has_no_actions_or_preview(client: TestClient) -> None:
    _, item = held_older_snapshot(client)

    result = resolved(client, item["id"], "history")

    assert (result["allowed_actions"], result["preview"]) == ([], None)


def test_reading_an_item_matches_what_the_hold_returned(client: TestClient) -> None:
    _, item = held_counted_event(client)

    assert get_item(client, item["id"]) == item


def test_list_shows_pending_items_by_default(client: TestClient) -> None:
    _, first = held_counted_event(client)
    second = held(post_snapshot(client, first["accounts"][0]["account_id"], 1, OLDER_AS_OF))
    resolved(client, first["id"], "missing")

    page = list_page(client)

    assert [i["id"] for i in page["review_items"]] == [second["id"]]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("pending", ["pending"]),
        ("resolved", ["resolved"]),
        ("dismissed", ["dismissed"]),
        ("all", ["dismissed", "resolved", "pending"]),
    ],
)
def test_list_filters_by_status(client: TestClient, status: str, expected: list[str]) -> None:
    account_id = account_with_latest_snapshot(client)
    pending, to_resolve, to_dismiss = (held(post_event(client, account_id, 100)) for _ in range(3))
    resolved(client, to_resolve["id"], "missing")
    resolved(client, to_dismiss["id"], "dismiss")
    names = {pending["id"]: "pending", to_resolve["id"]: "resolved", to_dismiss["id"]: "dismissed"}

    page = list_page(client, status=status)

    assert [names[i["id"]] for i in page["review_items"]] == expected
    assert [i["status"] for i in page["review_items"]] == expected


def test_list_status_that_is_not_known_is_unprocessable(client: TestClient) -> None:
    response = client.get(REVIEW_ITEMS_URL, params={"status": "open"})

    assert response.status_code == 422


def test_walking_the_pages_returns_every_item_once_newest_first(client: TestClient) -> None:
    account_id = account_with_latest_snapshot(client)
    ids = [held(post_event(client, account_id, 100 + n))["id"] for n in range(5)]
    seen: list[int] = []
    cursor = None

    while True:
        params: dict[str, str | int] = {"limit": 2}
        if cursor is not None:
            params["cursor"] = cursor
        page = list_page(client, **params)
        seen += [i["id"] for i in page["review_items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == ids[::-1]


def test_list_with_nothing_pending_is_an_empty_page(client: TestClient) -> None:
    page = list_page(client)

    assert page == {"review_items": [], "next_cursor": None}


@pytest.mark.parametrize("limit", [0, 101])
def test_list_limit_outside_1_to_100_is_unprocessable(client: TestClient, limit: int) -> None:
    response = client.get(REVIEW_ITEMS_URL, params={"limit": limit})

    assert response.status_code == 422


def test_malformed_cursor_is_unprocessable(client: TestClient) -> None:
    cursor = base64.urlsafe_b64encode(b"not-a-cursor").decode()

    response = client.get(REVIEW_ITEMS_URL, params={"cursor": cursor})

    assert response.status_code == 422


def test_listed_transfer_carries_both_accounts_and_its_preview(client: TestClient) -> None:
    chase, hyatt, item = held_transfer_behind_the_source(client)

    listed = list_page(client)["review_items"][0]

    assert [(a["account_id"], a["program_name"]) for a in listed["accounts"]] == [
        (chase, "Chase Ultimate Rewards"),
        (hyatt, "World of Hyatt"),
    ]
    assert [(o["account_id"], o["points"]) for o in listed["preview"]["offsets"]] == [(chase, 2_000)]
    assert listed["request"]["points_out"] == 2_000


def test_preview_is_computed_when_read(client: TestClient) -> None:
    account_id, item = held_older_snapshot(client)
    # An earn recorded since, dated before the old snapshot, shrinks the gap adjust would close.
    earn = held(post_event(client, account_id, 200, occurred_at=BACKDATED_AT))
    resolved(client, earn["id"], "missing")

    preview = get_item(client, item["id"])["preview"]

    assert (preview["ledger_points"], preview["gap"]) == (5_200, 100)


def test_list_shows_a_reopened_item_under_pending_with_its_previous_resolution(
    client: TestClient,
) -> None:
    _, item = held_counted_event(client)
    resolved_then_undone(client, item)

    pending = list_page(client, status="pending")["review_items"]

    assert [i["id"] for i in pending] == [item["id"]]
    assert [p["action"] for p in pending[0]["previous_resolutions"]] == ["missing"]
    assert list_page(client, status="resolved")["review_items"] == []


def test_list_shows_a_redecided_item_under_its_new_status(client: TestClient) -> None:
    _, item = held_counted_event(client)
    resolved_then_undone(client, item)
    resolved(client, item["id"], "dismiss")

    dismissed = list_page(client, status="dismissed")["review_items"]

    assert [i["id"] for i in dismissed] == [item["id"]]
    assert list_page(client, status="pending")["review_items"] == []


def test_list_keeps_an_item_with_an_event_not_undone_under_resolved(
    client: TestClient, db: Session
) -> None:
    item, _ = with_one_event_still_in_force(client, db)

    listed = list_page(client, status="resolved")["review_items"]

    assert [i["id"] for i in listed] == [item["id"]]
    assert list_page(client, status="pending")["review_items"] == []
