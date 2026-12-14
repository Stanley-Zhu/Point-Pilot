"""Transfer ratio request and response shapes."""

from pydantic import BaseModel, ConfigDict, Field

from app.ledger import MAX_RATIO_UNITS

# ids are BIGINT. An id past its range would fail in Postgres as a 500, so reject it here as a 422.
BIGINT_MAX = 2**63 - 1


# The bounds back up API input; app.ledger.validate_transfer_ratio is the authority.
class TransferRatioUnits(BaseModel):
    """PUT body: a ratio's program pair is fixed, so only its units change."""

    # to_units of the destination per from_units of the source: 3:1 is 3 and 1.
    from_units: int = Field(ge=1, le=MAX_RATIO_UNITS)
    to_units: int = Field(ge=1, le=MAX_RATIO_UNITS)


class TransferRatioCreate(TransferRatioUnits):
    from_program_id: int = Field(ge=1, le=BIGINT_MAX)
    to_program_id: int = Field(ge=1, le=BIGINT_MAX)


class TransferRatioRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    from_program_id: int
    to_program_id: int
    from_units: int
    to_units: int
