"""Drift test: the SQLAlchemy models and the Liquibase changelog must describe the same schema.

Liquibase cannot read the models, so every schema change is written twice: as a model and as SQL.
This test fails when the two copies disagree:
1. Liquibase has already built the real schema in `public` (conftest stops the run if not).
2. create_all builds a second copy from the models, in a scratch schema.
3. SQLAlchemy's inspector reads both, and each table must match: columns, keys, indexes, CHECKs.
All of it runs in one transaction that is rolled back, so the scratch schema never persists.

Not covered: grants (test_ledger_schema.py checks those) and views (models/views.py describes
account_balances, but create_all never builds it).
"""

from collections.abc import Iterator, Mapping
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.engine import Inspector

from app.models import Base
from app.settings import settings

CHANGELOG_SCHEMA = "public"
MODELS_SCHEMA = "drift_models"
# Liquibase's own bookkeeping, not part of the app's schema.
LIQUIBASE_TABLES = {"databasechangelog", "databasechangeloglock"}

Description = dict[str, dict[str, Any]]


# Mapping, not dict: the inspector returns TypedDicts (ReflectedIndex and friends), which a type
# checker accepts as a read-only Mapping but not as a dict, since a dict could have any key added.
def by_name(item: Mapping[str, object]) -> str:
    return str(item.get("name") or "")


def describe_table(inspector: Inspector, table: str, schema: str) -> dict[str, Any]:
    """Everything the inspector knows about one table, sorted by name so order never counts as drift."""
    columns: list[dict[str, object]] = [
        # Type objects don't compare by value, so compare the SQL they compile to, such as BIGINT.
        {**column, "type": column["type"].compile(dialect=inspector.dialect)}
        for column in inspector.get_columns(table, schema=schema)
    ]
    foreign_keys = [
        # The referred schema differs by design: public on one side, the scratch schema on the other.
        {key: value for key, value in fk.items() if key != "referred_schema"}
        for fk in inspector.get_foreign_keys(table, schema=schema)
    ]
    return {
        "columns": sorted(columns, key=by_name),
        "primary_key": inspector.get_pk_constraint(table, schema=schema),
        "foreign_keys": sorted(foreign_keys, key=by_name),
        "unique_constraints": sorted(inspector.get_unique_constraints(table, schema=schema), key=by_name),
        "indexes": sorted(inspector.get_indexes(table, schema=schema), key=by_name),
        "check_constraints": sorted(inspector.get_check_constraints(table, schema=schema), key=by_name),
    }


def describe_schema(inspector: Inspector, schema: str) -> Description:
    tables = set(inspector.get_table_names(schema=schema)) - LIQUIBASE_TABLES
    return {table: describe_table(inspector, table, schema) for table in sorted(tables)}


@pytest.fixture(scope="module")
def schemas(app_engine: Engine) -> Iterator[tuple[Description, Description]]:
    """(from the changelog, from the models). app_engine is requested so conftest's changeset check runs first."""
    url = settings.test_migration_database_url
    assert url is not None  # app_engine has already stopped the run if it is unset
    # The owner role, since building the scratch copy needs CREATE on the database.
    engine = create_engine(url)
    with engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(text(f"CREATE SCHEMA {MODELS_SCHEMA}"))
        # Unqualified names now land in the scratch schema. SET LOCAL ends with the transaction.
        connection.execute(text(f"SET LOCAL search_path TO {MODELS_SCHEMA}"))
        Base.metadata.create_all(connection)
        connection.execute(text(f"SET LOCAL search_path TO {CHANGELOG_SCHEMA}"))

        inspector = inspect(connection)
        yield describe_schema(inspector, CHANGELOG_SCHEMA), describe_schema(inspector, MODELS_SCHEMA)

        # Postgres DDL is transactional: this drops the scratch schema and everything in it.
        transaction.rollback()
    engine.dispose()


def test_changelog_and_models_have_the_same_tables(schemas: tuple[Description, Description]) -> None:
    from_changelog, from_models = schemas
    assert sorted(from_changelog) == sorted(from_models)


# One test per model table, so a failure names the table that drifted.
@pytest.mark.parametrize("table", sorted(Base.metadata.tables))
def test_table_matches_its_model(schemas: tuple[Description, Description], table: str) -> None:
    from_changelog, from_models = schemas
    assert from_changelog.get(table) == from_models.get(table)
