"""Read-only database views, described so routes can query them with select().

They live on their own MetaData, not Base.metadata, so Alembic autogenerate never
mistakes a view for a missing table. The views themselves are created by hand in migrations.
"""

from sqlalchemy import BigInteger, Column, MetaData, Table

views_metadata = MetaData()

# Created in migration f7c0b1f3c2d4. One row per account, 0 when it has no events.
# No ForeignKey: accounts is on Base.metadata, which this MetaData cannot see,
# so joins to it spell out the ON clause.
account_balances = Table(
    "account_balances",
    views_metadata,
    Column("account_id", BigInteger, primary_key=True),
    Column("points", BigInteger, nullable=False),
)
