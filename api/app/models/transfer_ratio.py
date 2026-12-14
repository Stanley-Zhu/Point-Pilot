"""One current transfer ratio per program pair, in one direction. Editable reference data."""

from sqlalchemy import ForeignKey, Identity, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TransferRatio(Base):
    __tablename__ = "transfer_ratios"
    # No CHECKs: positive units and different programs are rules in app/ledger.py.
    __table_args__ = (UniqueConstraint("from_program_id", "to_program_id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    # Indexed by the unique constraint, which leads with it.
    from_program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    to_program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"), index=True)
    # to_units of the destination per from_units of the source: 3:1 is 3 and 1.
    from_units: Mapped[int]
    to_units: Mapped[int]
