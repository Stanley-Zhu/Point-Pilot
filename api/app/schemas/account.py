"""Loyalty account request and response shapes."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Mirrors ck_accounts_status.
AccountStatus = Literal["active", "closed"]


class AccountCreate(BaseModel):
    # No status: every new account starts active. Closing one is its own action.
    program_id: int
    # Mirrors ck_accounts_member_ref_last_4: only the last 4, never a full member number.
    member_ref: str | None = Field(default=None, max_length=4)
    expires_at: date | None = None


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    program_id: int
    member_ref: str | None
    status: AccountStatus
    expires_at: date | None
