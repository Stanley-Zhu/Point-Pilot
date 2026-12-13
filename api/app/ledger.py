"""Ledger rules every writer shares: the API routes now, and later CSV import and the email worker.

Plain Python, not HTTP: callers translate LedgerRuleError into their own error (a 422, a skipped row).
"""

from datetime import UTC, date, datetime, time, timedelta

from app.models import Account

# A day of slack for clock skew and time zones; the ledger records what has already happened.
FUTURE_SLACK = timedelta(days=1)
# UTC+14 is the earliest time zone, so its midnight is the first instant any date can begin.
EARLIEST_ZONE_OFFSET = timedelta(hours=14)


class LedgerRuleError(ValueError):
    """An event breaks a ledger rule. The message names the field and is safe to show the user."""


def latest_occurred_at() -> datetime:
    return datetime.now(UTC) + FUTURE_SLACK


def today_utc() -> date:
    return datetime.now(UTC).date()


def latest_opened_on() -> date:
    """The same clock as latest_occurred_at, so an account can always hold an event dated now."""
    return latest_occurred_at().date()


def earliest_occurred_at(opened_on: date) -> datetime:
    return datetime.combine(opened_on, time.min, tzinfo=UTC) - EARLIEST_ZONE_OFFSET


def validate_occurred_at(account: Account, occurred_at: datetime) -> None:
    """occurred_at must fall between the account's opened_on and now + 1 day."""
    # opened_on has no time zone, so it counts from the start of that day in UTC+14, the earliest.
    if occurred_at < earliest_occurred_at(account.opened_on):
        raise LedgerRuleError(
            f"occurred_at must not be before account {account.id}'s opened_on, "
            f"{account.opened_on.isoformat()}."
        )
    if occurred_at > latest_occurred_at():
        raise LedgerRuleError("occurred_at must not be more than a day in the future.")
