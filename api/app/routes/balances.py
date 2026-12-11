"""Current balances: one row per account, summed from the ledger by the account_balances view."""

from fastapi import APIRouter
from sqlalchemy import select

from app.db import DbSession
from app.models import Account, Program
from app.models.views import account_balances
from app.schemas.balance import AccountBalance, BalancesRead

router = APIRouter(prefix="/balances", tags=["balances"])


@router.get("")
def list_balances(db: DbSession) -> BalancesRead:
    """Every account, closed ones included, ordered by program name and then account id.

    Closed accounts stay in the list with their status, so points left in one are never hidden.
    """
    query = (
        select(
            Account.id.label("account_id"),
            Account.program_id,
            Program.name.label("program_name"),
            Program.kind.label("program_kind"),
            Program.currency_name,
            Account.member_ref,
            Account.status,
            Account.expires_at,
            Program.expiry_rule,
            account_balances.c.points,
        )
        .join(Program, Program.id == Account.program_id)
        # The view has a row for every account (0 when it has no events), so an inner join
        # drops nothing. Its ON clause is spelled out: the view has no ForeignKey to accounts.
        .join(account_balances, account_balances.c.account_id == Account.id)
        .order_by(Program.name, Account.id)
    )
    rows = db.execute(query).mappings()
    return BalancesRead(accounts=[AccountBalance.model_validate(dict(row)) for row in rows])
