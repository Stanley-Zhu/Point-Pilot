"""The review queue: ledger writes held for a manual decision, and how each was resolved.

Both tables are insert-only, like the ledger. An item's status is derived from its current
resolution (none, or the one no later resolution supersedes) and whether that resolution's events
have all been undone, so nothing is ever updated. Re-deciding an undone item adds a resolution
that supersedes the current one; the constraints on review_resolutions make the database refuse
a second current decision.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    UniqueConstraint,
    func,
    text,
)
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
        # The target of the composite foreign keys that tie a resolution id to its item.
        UniqueConstraint("id", "review_item_id"),
        # Only resolutions of the same item can be superseded. Named by hand: the convention's
        # name is past Postgres's 63-character limit.
        ForeignKeyConstraint(
            ["supersedes_resolution_id", "review_item_id"],
            ["review_resolutions.id", "review_resolutions.review_item_id"],
            name="fk_review_resolutions_supersedes_resolution_id",
        ),
        # One first resolution per item. With each resolution superseded at most once (the
        # UNIQUE on supersedes_resolution_id), an item has at most one current resolution, so
        # two decisions racing can't both win. A partial unique index, since a UNIQUE constraint
        # can't have a WHERE; named uq_ for what it enforces.
        Index(
            "uq_review_resolutions_review_item_id_first",
            "review_item_id",
            unique=True,
            postgresql_where=text("supersedes_resolution_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    review_item_id: Mapped[int] = mapped_column(ForeignKey("review_items.id"), index=True)
    action: Mapped[str]
    resolved_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # The snapshot an adjust or history resolution stored. UNIQUE: one resolution stores it. A
    # re-decision of a snapshot item reuses the snapshot its first resolution stored and leaves
    # this null.
    snapshot_id: Mapped[int | None] = mapped_column(
        ForeignKey("balance_snapshots.id"), unique=True
    )
    # The item's resolution this one replaced, once every event that one wrote was undone; null
    # for the item's first resolution. UNIQUE: a resolution is superseded at most once.
    supersedes_resolution_id: Mapped[int | None] = mapped_column(unique=True)
