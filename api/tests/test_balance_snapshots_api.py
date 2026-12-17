"""The /api/v1/accounts/{account_id}/snapshots routes, called over HTTP through TestClient."""

import base64
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ledger import RecordedSnapshot, record_event, record_snapshot
from app.models import Account, BalanceSnapshot, LedgerEvent
from app.routes import balance_snapshots

HYATT = {"name": "World of Hyatt", "kind": "hotel", "currency_name": "points"}
OPENED_ON = "2020-01-01"
EARNED_AT = "2026-11-01T09:30:00Z"
AS_OF = "2026-12-01T00:00:00Z"


def create_account(
    client: TestClient, opened_on: str = OPENED_ON, **program_overrides: object
) -> int:
    program = client.post("/api/v1/programs", json={**HYATT, **program_overrides})
    assert program.status_code == 201, program.text
    account = client.post(
        "/api/v1/accounts", json={"program_id": program.json()["id"], "opened_on": opened_on}
    )
    assert account.status_code == 201, account.text
    return account.json()["id"]


def snapshots_url(account_id: int) -> str:
    return f"/api/v1/accounts/{account_id}/snapshots"


def events_url(account_id: int) -> str:
    return f"/api/v1/accounts/{account_id}/events"


def create_event(
    client: TestClient, account_id: int, kind: str = "earn", points: int = 5_000, **overrides: object
) -> dict[str, Any]:
    body = {"kind": kind, "points": points, "occurred_at": EARNED_AT, **overrides}
    response = client.post(events_url(account_id), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def post_snapshot(
    client: TestClient, account_id: int, points: int = 5_000, **overrides: object
) -> Any:
    body = {"points": points, "balance_as_of": AS_OF, **overrides}
    return client.post(snapshots_url(account_id), json=body)


def create_snapshot(
    client: TestClient, account_id: int, points: int = 5_000, **overrides: object
) -> dict[str, Any]:
    """POST a valid snapshot; tests override only the fields they are checking."""
    response = post_snapshot(client, account_id, points, **overrides)
    assert response.status_code == 201, response.text
    return response.json()


def reverse(client: TestClient, account_id: int, event_id: int) -> Any:
    return client.post(f"{events_url(account_id)}/{event_id}/reversal")


def points_of(client: TestClient, account_id: int) -> int:
    balances = client.get("/api/v1/balances").json()["accounts"]
    return next(a["points"] for a in balances if a["account_id"] == account_id)


def event_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(LedgerEvent)) or 0


def snapshot_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(BalanceSnapshot)) or 0


def list_page(client: TestClient, account_id: int, **params: str | int) -> dict[str, Any]:
    response = client.get(snapshots_url(account_id), params=params)
    assert response.status_code == 200, response.text
    return response.json()


# Recording


def test_create_returns_the_snapshot_with_every_column(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)

    recorded = create_snapshot(client, account_id, 5_000, external_ref="stmt-2026-12")

    assert recorded == {
        "snapshot": {
            "id": recorded["snapshot"]["id"],
            "account_id": account_id,
            "points": 5_000,
            "balance_as_of": "2026-12-01T00:00:00Z",
            "source": "manual",
            "external_ref": "stmt-2026-12",
            "adjust_event_id": None,
            "adjust_reversed": False,
        },
        "ledger_points": 5_000,
        "adjust": None,
    }


def test_create_saves_the_snapshot_row(client: TestClient, db: Session) -> None:
    account_id = create_account(client)

    recorded = create_snapshot(client, account_id, 0)

    snapshot = db.get(BalanceSnapshot, recorded["snapshot"]["id"])
    assert snapshot is not None
    assert (snapshot.account_id, snapshot.points, snapshot.source) == (account_id, 0, "manual")


def test_external_ref_defaults_to_null(client: TestClient) -> None:
    recorded = create_snapshot(client, create_account(client), 0)

    assert recorded["snapshot"]["external_ref"] is None


def test_source_in_the_body_is_ignored(client: TestClient) -> None:
    recorded = create_snapshot(client, create_account(client), 0, source="email")

    assert recorded["snapshot"]["source"] == "manual"


def test_snapshot_in_step_with_the_ledger_writes_no_adjust(client: TestClient, db: Session) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)
    before = event_count(db)

    recorded = create_snapshot(client, account_id, 5_000)

    assert recorded["adjust"] is None
    assert event_count(db) == before


def test_snapshot_above_the_ledger_writes_a_positive_adjust(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)

    recorded = create_snapshot(client, account_id, 5_750)

    assert recorded["ledger_points"] == 5_000
    assert recorded["adjust"]["points"] == 750


def test_snapshot_below_the_ledger_writes_a_negative_adjust(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)

    recorded = create_snapshot(client, account_id, 4_200)

    assert recorded["ledger_points"] == 5_000
    assert recorded["adjust"]["points"] == -800


def test_snapshot_of_zero_adjusts_the_ledger_down_to_zero(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)

    recorded = create_snapshot(client, account_id, 0)

    assert recorded["adjust"]["points"] == -5_000


def test_snapshot_on_an_account_with_no_events_adjusts_from_zero(client: TestClient) -> None:
    account_id = create_account(client)

    recorded = create_snapshot(client, account_id, 12_000)

    assert recorded["ledger_points"] == 0
    assert recorded["adjust"]["points"] == 12_000


def test_adjust_is_a_reconciliation_adjust_linked_to_the_snapshot(client: TestClient) -> None:
    account_id = create_account(client)

    recorded = create_snapshot(client, account_id, 1_000)

    assert recorded["adjust"] == {
        "id": recorded["adjust"]["id"],
        "account_id": account_id,
        "kind": "adjust",
        "points": 1_000,
        "occurred_at": "2026-12-01T00:00:00Z",
        "recorded_at": recorded["adjust"]["recorded_at"],
        "source": "reconciliation",
        "external_ref": None,
        "note": None,
        "transfer_group_id": None,
        "reverses_event_id": None,
        "snapshot_id": recorded["snapshot"]["id"],
        "review_item_id": None,
        "review_resolution_id": None,
    }


def test_snapshot_names_its_adjust(client: TestClient) -> None:
    recorded = create_snapshot(client, create_account(client), 1_000)

    assert recorded["snapshot"]["adjust_event_id"] == recorded["adjust"]["id"]


def test_adjust_is_saved_in_the_ledger(client: TestClient, db: Session) -> None:
    recorded = create_snapshot(client, create_account(client), 1_000)

    adjust = db.get(LedgerEvent, recorded["adjust"]["id"])
    assert adjust is not None
    assert (adjust.source, adjust.snapshot_id) == ("reconciliation", recorded["snapshot"]["id"])


def test_adjust_appears_in_the_accounts_events(client: TestClient) -> None:
    account_id = create_account(client)
    recorded = create_snapshot(client, account_id, 1_000)

    events = client.get(events_url(account_id)).json()["events"]

    assert events == [recorded["adjust"]]


def test_balance_reflects_the_adjust(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)
    create_snapshot(client, account_id, 4_200)

    points = points_of(client, account_id)

    assert points == 4_200


def test_backdated_snapshot_only_counts_events_up_to_balance_as_of(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000, occurred_at="2026-11-01T00:00:00Z")
    create_event(client, account_id, points=2_000, occurred_at="2026-12-10T00:00:00Z")

    recorded = create_snapshot(client, account_id, 5_300, balance_as_of="2026-12-01T00:00:00Z")

    assert recorded["ledger_points"] == 5_000
    assert recorded["adjust"]["points"] == 300


def test_backdated_adjust_keeps_later_events_in_the_balance(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000, occurred_at="2026-11-01T00:00:00Z")
    create_event(client, account_id, points=2_000, occurred_at="2026-12-10T00:00:00Z")
    create_snapshot(client, account_id, 5_300, balance_as_of="2026-12-01T00:00:00Z")

    points = points_of(client, account_id)

    assert points == 7_300


def test_event_at_exactly_balance_as_of_counts_toward_the_ledger_balance(
    client: TestClient,
) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000, occurred_at=AS_OF)

    recorded = create_snapshot(client, account_id, 5_000, balance_as_of=AS_OF)

    assert recorded["adjust"] is None


def test_only_that_accounts_events_count_toward_the_ledger_balance(client: TestClient) -> None:
    hyatt = create_account(client)
    marriott = create_account(client, name="Marriott Bonvoy")
    create_event(client, marriott, points=9_000)

    recorded = create_snapshot(client, hyatt, 0)

    assert recorded["adjust"] is None


def test_recording_the_same_snapshot_twice_writes_one_adjust(client: TestClient, db: Session) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)
    create_snapshot(client, account_id, 4_200)
    before = event_count(db)

    again = create_snapshot(client, account_id, 4_200)

    assert again["adjust"] is None
    assert event_count(db) == before


def test_snapshot_on_a_closed_account_is_allowed(client: TestClient, db: Session) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)
    db.get_one(Account, account_id).status = "closed"
    db.flush()

    recorded = create_snapshot(client, account_id, 0)

    assert recorded["adjust"]["points"] == -5_000


# Validation


@pytest.mark.parametrize("points", [-1, 10**12 + 1])
def test_points_outside_0_to_the_cap_are_unprocessable(client: TestClient, points: int) -> None:
    response = post_snapshot(client, create_account(client), points)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "points"]


def test_points_at_the_cap_are_accepted(client: TestClient) -> None:
    recorded = create_snapshot(client, create_account(client), 10**12)

    assert recorded["adjust"]["points"] == 10**12


@pytest.mark.parametrize(
    "balance_as_of",
    ["1969-12-31T23:59:59Z", "not a date", "2026-12-01T00:00:00"],
    ids=["before 1970", "not a date", "no time zone"],
)
def test_balance_as_of_that_is_not_valid_is_unprocessable(
    client: TestClient, balance_as_of: str
) -> None:
    response = post_snapshot(client, create_account(client), balance_as_of=balance_as_of)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "balance_as_of"]


def test_balance_as_of_more_than_a_day_ahead_is_unprocessable(client: TestClient) -> None:
    ahead = (datetime.now(UTC) + timedelta(days=1, minutes=5)).isoformat()

    response = post_snapshot(client, create_account(client), balance_as_of=ahead)

    assert response.status_code == 422
    assert "balance_as_of must not be more than a day in the future." in response.text


def test_balance_as_of_before_the_accounts_opened_on_is_unprocessable(client: TestClient) -> None:
    account_id = create_account(client, opened_on="2026-06-01")

    response = post_snapshot(client, account_id, balance_as_of="2026-05-01T00:00:00Z")

    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"balance_as_of must not be before account {account_id}'s opened_on, 2026-06-01."
    )


def test_rejected_snapshot_saves_nothing(client: TestClient, db: Session) -> None:
    account_id = create_account(client, opened_on="2026-06-01")
    snapshots, events = snapshot_count(db), event_count(db)

    post_snapshot(client, account_id, 1_000, balance_as_of="2026-05-01T00:00:00Z")

    assert (snapshot_count(db), event_count(db)) == (snapshots, events)


def test_failed_create_leaves_the_session_usable(client: TestClient) -> None:
    account_id = create_account(client, opened_on="2026-06-01")
    post_snapshot(client, account_id, 1_000, balance_as_of="2026-05-01T00:00:00Z")

    # The route rolled back, so the next request on the same session still works.
    create_snapshot(client, account_id, 1_000)


def test_create_on_unknown_account_is_not_found(client: TestClient) -> None:
    response = post_snapshot(client, 999999)

    assert response.status_code == 404
    assert response.json()["detail"] == "Account 999999 not found."


def test_create_account_id_past_bigint_is_rejected_before_the_database(client: TestClient) -> None:
    response = post_snapshot(client, 2**63)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["path", "account_id"]


# Listing


def snapshots_a_day_apart(client: TestClient, account_id: int, count: int) -> list[int]:
    """count snapshots on consecutive days; returns their ids newest first, the order the list uses."""
    ids = [
        create_snapshot(client, account_id, 0, balance_as_of=f"2026-11-{day + 1:02d}T00:00:00Z")[
            "snapshot"
        ]["id"]
        for day in range(count)
    ]
    return ids[::-1]


def test_list_for_an_account_with_no_snapshots_is_an_empty_page(client: TestClient) -> None:
    response = client.get(snapshots_url(create_account(client)))

    assert response.status_code == 200
    assert response.json() == {"snapshots": [], "next_cursor": None}


def test_list_is_newest_balance_as_of_first(client: TestClient, db: Session) -> None:
    account_id = create_account(client)
    older = create_snapshot(client, account_id, 0, balance_as_of="2026-10-01T00:00:00Z")
    newer = create_snapshot(client, account_id, 0, balance_as_of="2026-12-01T00:00:00Z")
    # Inserted directly, since the API rejects a snapshot older than the latest: a higher id with
    # an earlier balance_as_of shows the list orders by balance_as_of, not by id.
    middle = BalanceSnapshot(
        account_id=account_id,
        points=0,
        balance_as_of=datetime(2026, 11, 1, tzinfo=UTC),
        source="manual",
    )
    db.add(middle)
    db.flush()

    page = list_page(client, account_id)

    assert [s["id"] for s in page["snapshots"]] == [
        newer["snapshot"]["id"],
        middle.id,
        older["snapshot"]["id"],
    ]


def test_list_breaks_balance_as_of_ties_by_newest_id(client: TestClient) -> None:
    account_id = create_account(client)
    first = create_snapshot(client, account_id, 0)
    second = create_snapshot(client, account_id, 0)

    page = list_page(client, account_id)

    assert [s["id"] for s in page["snapshots"]] == [second["snapshot"]["id"], first["snapshot"]["id"]]


def test_list_only_returns_that_accounts_snapshots(client: TestClient) -> None:
    hyatt = create_account(client)
    marriott = create_account(client, name="Marriott Bonvoy")
    create_snapshot(client, hyatt, 0)
    marriott_snapshot = create_snapshot(client, marriott, 0)

    page = list_page(client, marriott)

    assert page["snapshots"] == [marriott_snapshot["snapshot"]]


def test_list_names_each_snapshots_adjust_or_null(client: TestClient) -> None:
    account_id = create_account(client)
    in_step = create_snapshot(client, account_id, 0, balance_as_of="2026-11-01T00:00:00Z")
    adjusted = create_snapshot(client, account_id, 700, balance_as_of="2026-12-01T00:00:00Z")

    page = list_page(client, account_id)

    assert [s["adjust_event_id"] for s in page["snapshots"]] == [adjusted["adjust"]["id"], None]
    assert page["snapshots"] == [adjusted["snapshot"], in_step["snapshot"]]


def test_list_returns_25_snapshots_by_default(client: TestClient) -> None:
    account_id = create_account(client)
    ids = snapshots_a_day_apart(client, account_id, 26)

    page = list_page(client, account_id)

    assert [s["id"] for s in page["snapshots"]] == ids[:25]
    assert page["next_cursor"] is not None


def test_list_returns_the_requested_limit(client: TestClient) -> None:
    account_id = create_account(client)
    ids = snapshots_a_day_apart(client, account_id, 5)

    page = list_page(client, account_id, limit=2)

    assert [s["id"] for s in page["snapshots"]] == ids[:2]


@pytest.mark.parametrize("limit", [0, 101])
def test_list_limit_outside_1_to_100_is_unprocessable(client: TestClient, limit: int) -> None:
    response = client.get(snapshots_url(create_account(client)), params={"limit": limit})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "limit"]


def test_walking_the_pages_returns_every_snapshot_once_in_order(client: TestClient) -> None:
    account_id = create_account(client)
    # Two on 11-04, third and fourth newest, so the first page of 3 ends inside a tie broken by id.
    days = ["01", "02", "03", "04", "04", "05", "06"]
    ids = [
        create_snapshot(client, account_id, 0, balance_as_of=f"2026-11-{day}T00:00:00Z")[
            "snapshot"
        ]["id"]
        for day in days
    ]
    expected = ids[::-1]
    seen: list[int] = []
    cursor = None

    while True:
        params: dict[str, str | int] = {"limit": 3}
        if cursor is not None:
            params["cursor"] = cursor
        page = list_page(client, account_id, **params)
        seen += [s["id"] for s in page["snapshots"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == expected


def test_last_page_has_a_null_next_cursor(client: TestClient) -> None:
    account_id = create_account(client)
    ids = snapshots_a_day_apart(client, account_id, 3)
    first = list_page(client, account_id, limit=2)

    last = list_page(client, account_id, limit=2, cursor=first["next_cursor"])

    assert [s["id"] for s in last["snapshots"]] == ids[2:]
    assert last["next_cursor"] is None


@pytest.mark.parametrize(
    "cursor",
    ["not base64!", base64.urlsafe_b64encode(b"2026-11-01T00:00:00|1").decode()],
    ids=["not base64", "naive time"],
)
def test_malformed_cursor_is_unprocessable(client: TestClient, cursor: str) -> None:
    response = client.get(snapshots_url(create_account(client)), params={"cursor": cursor})

    assert response.status_code == 422
    assert response.json()["detail"] == "cursor is not valid."


def test_list_for_unknown_account_is_not_found(client: TestClient) -> None:
    response = client.get(snapshots_url(999999))

    assert response.status_code == 404
    assert response.json()["detail"] == "Account 999999 not found."


# Undo


def test_undoing_the_adjust_reverses_only_the_adjust(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)
    adjust = create_snapshot(client, account_id, 4_200)["adjust"]

    response = reverse(client, account_id, adjust["id"])

    assert response.status_code == 201, response.text
    reversals = response.json()["reversals"]
    assert [(r["reverses_event_id"], r["points"]) for r in reversals] == [(adjust["id"], 800)]


def test_adjusts_reversal_is_manual_and_not_linked_to_the_snapshot(client: TestClient) -> None:
    account_id = create_account(client)
    adjust = create_snapshot(client, account_id, 1_000)["adjust"]

    reversal = reverse(client, account_id, adjust["id"]).json()["reversals"][0]

    assert (reversal["kind"], reversal["source"], reversal["snapshot_id"]) == (
        "reversal",
        "manual",
        None,
    )


def test_undoing_the_adjust_restores_the_balance_before_it(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)
    adjust = create_snapshot(client, account_id, 4_200)["adjust"]

    reverse(client, account_id, adjust["id"])

    assert points_of(client, account_id) == 5_000


def test_undoing_the_adjust_keeps_the_snapshot(client: TestClient) -> None:
    account_id = create_account(client)
    recorded = create_snapshot(client, account_id, 1_000)

    reverse(client, account_id, recorded["adjust"]["id"])

    page = list_page(client, account_id)

    assert [s["id"] for s in page["snapshots"]] == [recorded["snapshot"]["id"]]


def test_in_step_snapshot_is_not_adjust_reversed(client: TestClient) -> None:
    account_id = create_account(client)

    recorded = create_snapshot(client, account_id, 0)

    assert recorded["snapshot"]["adjust_reversed"] is False


def test_snapshot_with_a_live_adjust_is_not_adjust_reversed(client: TestClient) -> None:
    account_id = create_account(client)

    recorded = create_snapshot(client, account_id, 1_000)

    assert recorded["snapshot"]["adjust_reversed"] is False


def test_live_adjust_is_listed_as_not_reversed(client: TestClient) -> None:
    account_id = create_account(client)
    create_snapshot(client, account_id, 1_000)

    page = list_page(client, account_id)

    assert page["snapshots"][0]["adjust_reversed"] is False


def test_undoing_the_adjust_lists_the_snapshot_as_adjust_reversed(client: TestClient) -> None:
    account_id = create_account(client)
    recorded = create_snapshot(client, account_id, 1_000)
    reverse(client, account_id, recorded["adjust"]["id"])

    page = list_page(client, account_id)

    assert page["snapshots"] == [{**recorded["snapshot"], "adjust_reversed": True}]


def test_new_snapshot_after_an_undone_adjust_is_not_adjust_reversed(client: TestClient) -> None:
    account_id = create_account(client)
    first = create_snapshot(client, account_id, 1_000)
    reverse(client, account_id, first["adjust"]["id"])

    again = create_snapshot(client, account_id, 1_000)

    assert again["snapshot"]["adjust_reversed"] is False


def test_paging_is_correct_with_reversed_adjusts_mixed_in(client: TestClient) -> None:
    account_id = create_account(client)
    # A gap on every snapshot (each 1_000 above the last), so each writes an adjust; every other
    # adjust is undone.
    recorded = [
        create_snapshot(
            client, account_id, 1_000 * (day + 1), balance_as_of=f"2026-11-0{day + 1}T00:00:00Z"
        )
        for day in range(7)
    ]
    for undone in recorded[::2]:
        reverse(client, account_id, undone["adjust"]["id"])
    expected = [(r["snapshot"]["id"], i % 2 == 0) for i, r in enumerate(recorded)][::-1]
    seen: list[tuple[int, bool]] = []
    cursor = None

    while True:
        params: dict[str, str | int] = {"limit": 3}
        if cursor is not None:
            params["cursor"] = cursor
        page = list_page(client, account_id, **params)
        seen += [(s["id"], s["adjust_reversed"]) for s in page["snapshots"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == expected


def test_undoing_the_adjust_twice_is_a_conflict(client: TestClient) -> None:
    account_id = create_account(client)
    adjust = create_snapshot(client, account_id, 1_000)["adjust"]
    reverse(client, account_id, adjust["id"])

    response = reverse(client, account_id, adjust["id"])

    assert response.status_code == 409


def test_snapshot_dated_after_an_undone_adjust_reconciles_again(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)
    adjust = create_snapshot(client, account_id, 4_200)["adjust"]
    reverse(client, account_id, adjust["id"])

    again = create_snapshot(client, account_id, 4_200, balance_as_of=datetime.now(UTC).isoformat())

    assert again["ledger_points"] == 5_000
    assert again["adjust"]["points"] == -800


def test_snapshot_after_an_undone_earn_does_not_count_it(client: TestClient) -> None:
    account_id = create_account(client)
    earn = create_event(client, account_id, points=100, occurred_at="2026-11-01T00:00:00Z")
    reverse(client, account_id, earn["id"])

    # The reversal is dated now, after AS_OF, but the undone earn counts as never having happened.
    recorded = create_snapshot(client, account_id, 0, balance_as_of="2026-12-01T00:00:00Z")

    assert recorded["ledger_points"] == 0
    assert recorded["adjust"] is None
    assert points_of(client, account_id) == 0


def test_reentering_a_statement_after_undoing_its_adjust_adjusts_again(client: TestClient) -> None:
    account_id = create_account(client)
    create_event(client, account_id, points=5_000)
    adjust = create_snapshot(client, account_id, 4_200)["adjust"]
    reverse(client, account_id, adjust["id"])

    again = create_snapshot(client, account_id, 4_200)

    assert again["ledger_points"] == 5_000
    assert again["adjust"]["points"] == -800
    assert points_of(client, account_id) == 4_200


# Order


def test_snapshot_older_than_the_latest_is_held_for_review(client: TestClient) -> None:
    account_id = create_account(client)
    latest = create_snapshot(client, account_id, 100, balance_as_of="2026-12-10T00:00:00Z")

    response = post_snapshot(client, account_id, 100, balance_as_of="2026-12-01T00:00:00Z")

    assert response.status_code == 202, response.text
    item = response.json()
    assert (item["kind"], item["status"]) == ("snapshot", "pending")
    assert item["request"]["balance_as_of"] == "2026-12-01T00:00:00Z"
    assert [c["snapshot_id"] for c in item["conflicts"]] == [latest["snapshot"]["id"]]


def test_held_older_snapshot_does_not_double_count_the_gap(client: TestClient) -> None:
    account_id = create_account(client)
    create_snapshot(client, account_id, 100, balance_as_of="2026-12-10T00:00:00Z")

    post_snapshot(client, account_id, 100, balance_as_of="2026-12-01T00:00:00Z")

    assert points_of(client, account_id) == 100


def test_held_older_snapshot_saves_no_snapshot_or_event(client: TestClient, db: Session) -> None:
    account_id = create_account(client)
    create_snapshot(client, account_id, 100, balance_as_of="2026-12-10T00:00:00Z")
    before = (snapshot_count(db), event_count(db))

    post_snapshot(client, account_id, 100, balance_as_of="2026-12-01T00:00:00Z")

    assert (snapshot_count(db), event_count(db)) == before


def test_snapshot_as_of_the_same_time_as_the_latest_is_accepted(client: TestClient) -> None:
    account_id = create_account(client)
    create_snapshot(client, account_id, 100, balance_as_of="2026-12-10T00:00:00Z")

    response = post_snapshot(client, account_id, 100, balance_as_of="2026-12-10T00:00:00Z")

    assert response.status_code == 201, response.text


def test_another_accounts_later_snapshot_does_not_block_an_earlier_one(client: TestClient) -> None:
    hyatt = create_account(client)
    marriott = create_account(client, name="Marriott Bonvoy")
    create_snapshot(client, marriott, 0, balance_as_of="2026-12-10T00:00:00Z")

    response = post_snapshot(client, hyatt, 0, balance_as_of="2026-12-01T00:00:00Z")

    assert response.status_code == 201, response.text


# One adjust per snapshot


def test_second_adjust_for_a_snapshot_is_a_conflict(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id = create_account(client)
    first = create_snapshot(client, account_id, 1_000)

    def record_a_second_adjust(db: Session, account: Account, **fields: Any) -> RecordedSnapshot:
        # A writer bug the database must catch: an extra adjust for a snapshot that has one.
        recorded = record_snapshot(db, account, **fields)
        record_event(
            db,
            account,
            kind="adjust",
            points=1,
            occurred_at=recorded.snapshot.balance_as_of,
            source="reconciliation",
            snapshot_id=first["snapshot"]["id"],
        )
        return recorded

    monkeypatch.setattr(balance_snapshots, "submit_snapshot", record_a_second_adjust)

    response = post_snapshot(client, account_id, 1_000)

    assert response.status_code == 409
    assert response.json()["detail"] == "The snapshot already has a reconciliation adjust."
