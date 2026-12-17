"""The review queue: ledger writes held for a manual decision, and how each was resolved.

Both tables are insert-only, like the ledger. An item's status is derived from whether it has a
resolution row, so nothing is ever updated, and the resolution's primary key (the item's id)
makes the database refuse a second resolution of the same item.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Identity, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ReviewItem(Base):
    __tablename__ = "review_items"
    __table_args__ = (
        CheckConstraint("kind IN ('snapshot', 'event', 'transfer')", name="kind"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    kind: Mapped[str]
    # The snapshot's or event's account, or a transfer's source account.
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    # A transfer's destination account; null for the other kinds.
    to_account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    # The held write's arguments, one of app.review_queue's Held* shapes by kind. JSON, not typed
    # columns: three different shapes, kept as asked and re-read through the same model.
    request: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The latest snapshot on each account that the request conflicted with when it was held.
    held_by_snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("balance_snapshots.id"))
    to_held_by_snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("balance_snapshots.id")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ReviewResolution(Base):
    __tablename__ = "review_resolutions"
    __table_args__ = (
        CheckConstraint(
            "action IN ('adjust', 'history', 'missing', 'already_counted', 'dismiss')",
            name="action",
        ),
    )

    # The primary key, so an item can be resolved only once.
    review_item_id: Mapped[int] = mapped_column(
        ForeignKey("review_items.id"), primary_key=True, autoincrement=False
    )
    action: Mapped[str]
    resolved_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # The snapshot an adjust or history resolution stored. UNIQUE: one resolution stores it.
    snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("balance_snapshots.id"), unique=True
    )
