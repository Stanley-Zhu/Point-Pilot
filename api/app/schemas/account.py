"""Loyalty account request and response shapes."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ledger import EARLIEST_OCCURRED_AT, latest_opened_on, today_utc

# Mirrors ck_accounts_status.
AccountStatus = Literal["active", "closed"]


class AccountCreate(BaseModel):
    # No status: every new account starts active. Closing one is its own action.
    program_id: int
    # Mirrors ck_accounts_member_ref_last_4: only the last 4, never a full member number.
    member_ref: str | None = Field(default=None, max_length=4)
    expires_at: date | None = None
    # Not before 1970, occurred_at's floor, so any account can hold events from its first day.
    opened_on: date = Field(default_factory=today_utc, ge=EARLIEST_OCCURRED_AT.date())

    @field_validator("opened_on")
    @classmethod
    def opened_on_not_in_the_future(cls, value: date) -> date:
        # Same UTC clock and slack as occurred_at, so "today" anywhere in the world is accepted.
        if value > latest_opened_on():
            raise ValueError("opened_on must not be in the future.")
        return value


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    program_id: int
    member_ref: str | None
    status: AccountStatus
    expires_at: date | None
    opened_on: date
