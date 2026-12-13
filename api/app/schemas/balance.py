"""Balance response shapes. A balance is read from the account_balances view, never stored."""

from datetime import date

from pydantic import BaseModel

from app.schemas.account import AccountStatus
from app.schemas.program import ProgramKind


class AccountBalance(BaseModel):
    """One account, its program, and the current sum of its ledger events."""

    account_id: int
    program_id: int
    program_name: str
    program_kind: ProgramKind
    currency_name: str
    member_ref: str | None
    status: AccountStatus
    expires_at: date | None
    # The program's free-text rule, shown next to expires_at.
    expiry_rule: str | None
    # Can be negative: the ledger allows it, and hiding it would hide a data problem.
    points: int


class BalancesRead(BaseModel):
    """GET /api/v1/balances response."""

    # An object, not a bare list, so portfolio-level fields (such as an estimated value,
    # once valuations exist) can be added without breaking clients.
    accounts: list[AccountBalance]
