"""Transfer ratios: one current ratio per program pair, listed, added and edited.

Transfers check points_in against these. Editing a ratio never touches past transfers, which
keep the amounts they recorded. There is no delete (no grant); edit the units instead.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, status
from psycopg import errors
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db import DbSession
from app.ledger import LedgerRuleError, validate_transfer_ratio
from app.models import TransferRatio
from app.schemas.transfer_ratio import (
    BIGINT_MAX,
    TransferRatioCreate,
    TransferRatioRead,
    TransferRatioUnits,
)

router = APIRouter(prefix="/transfer-ratios", tags=["transfer ratios"])

RatioId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]

# The body field each program foreign key checks, so a 422 names it.
PROGRAM_FOREIGN_KEYS = {
    "fk_transfer_ratios_from_program_id_programs": "from_program_id",
    "fk_transfer_ratios_to_program_id_programs": "to_program_id",
}


def unprocessable(exc: LedgerRuleError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


@router.get("")
def list_transfer_ratios(db: DbSession) -> list[TransferRatioRead]:
    ratios = db.scalars(select(TransferRatio).order_by(TransferRatio.id))
    return [TransferRatioRead.model_validate(ratio) for ratio in ratios]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_transfer_ratio(body: TransferRatioCreate, db: DbSession) -> TransferRatioRead:
    try:
        validate_transfer_ratio(
            body.from_program_id, body.to_program_id, body.from_units, body.to_units
        )
    except LedgerRuleError as exc:
        raise unprocessable(exc) from exc
    ratio = TransferRatio(**body.model_dump())
    db.add(ratio)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        orig = exc.orig
        # The foreign keys decide whether the programs exist. 422, not 404: the URL is fine,
        # the bad value is in the request body.
        if isinstance(orig, errors.ForeignKeyViolation):
            field = PROGRAM_FOREIGN_KEYS.get(orig.diag.constraint_name or "")
            if field is not None:
                program_id = body.model_dump()[field]
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    f"{field}: program {program_id} not found.",
                ) from exc
        # The unique constraint decides, rather than checking first: two requests at once
        # would both pass a check, but only one insert wins.
        if isinstance(orig, errors.UniqueViolation) and (
            orig.diag.constraint_name == "uq_transfer_ratios_from_program_id_to_program_id"
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"A transfer ratio from program {body.from_program_id} to program "
                f"{body.to_program_id} already exists; edit it instead.",
            ) from exc
        raise
    return TransferRatioRead.model_validate(ratio)


@router.put("/{ratio_id}")
def update_transfer_ratio(
    ratio_id: RatioId, body: TransferRatioUnits, db: DbSession
) -> TransferRatioRead:
    """Replace the ratio's units. Past transfers keep the amounts they recorded."""
    ratio = db.get(TransferRatio, ratio_id)
    if ratio is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Transfer ratio {ratio_id} not found.")
    try:
        validate_transfer_ratio(
            ratio.from_program_id, ratio.to_program_id, body.from_units, body.to_units
        )
    except LedgerRuleError as exc:
        raise unprocessable(exc) from exc
    ratio.from_units = body.from_units
    ratio.to_units = body.to_units
    db.commit()
    return TransferRatioRead.model_validate(ratio)
