"""Shared fixtures: check pointpilot_test is fully migrated, then give each test a rolled-back session.

Liquibase builds the test schema before pytest runs, not pytest itself:
    docker compose run --rm liquibase update-testing-rollback --url=jdbc:postgresql://postgres:5432/pointpilot_test
"""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.main import app
from app.settings import settings

# db/changelog lives in api/, one folder up from tests/.
CHANGELOG_DIR = Path(__file__).resolve().parent.parent / "db" / "changelog"
MASTER_CHANGELOG = CHANGELOG_DIR / "db.changelog-master.yaml"

MIGRATE_TEST_DB = (
    "docker compose run --rm liquibase update-testing-rollback "
    "--url=jdbc:postgresql://postgres:5432/pointpilot_test"
)


def require_url(url: str | None, env_name: str) -> str:
    if url is None:
        pytest.exit(f"{env_name} is not set. Copy it from .env.example into api/.env.", returncode=1)
    return url


def declared_changesets() -> set[tuple[str, str]]:
    """Every (author, id) the changelog declares, read from the files the master includes.

    Regex rather than a YAML parser: the master only holds `file:` lines, and this avoids a dependency.
    """
    files = re.findall(r"^\s*file:\s*(\S+)", MASTER_CHANGELOG.read_text(encoding="utf-8"), re.MULTILINE)
    declared: set[tuple[str, str]] = set()
    for name in files:
        sql = (CHANGELOG_DIR / name).read_text(encoding="utf-8")
        declared |= set(re.findall(r"^--changeset\s+([^:\s]+):(\S+)", sql, re.MULTILINE))
    return declared


@pytest.fixture(scope="session")
def app_engine() -> Iterator[Engine]:
    """Stop early if Liquibase has not applied every changeset, then connect as the app role."""
    # The owner reads databasechangelog; pointpilot_admin has no grant on it.
    owner_engine = create_engine(
        require_url(settings.test_migration_database_url, "TEST_MIGRATION_DATABASE_URL")
    )
    with owner_engine.connect() as connection:
        # to_regclass returns NULL instead of erroring when the table does not exist yet.
        has_log = connection.execute(text("SELECT to_regclass('databasechangelog')")).scalar()
        applied: set[tuple[str, str]] = set()
        if has_log:
            rows = connection.execute(text("SELECT author, id FROM databasechangelog"))
            applied = {(str(author), str(id_)) for author, id_ in rows}
    owner_engine.dispose()

    missing = declared_changesets() - applied
    if missing:
        names = ", ".join(f"{author}:{id_}" for author, id_ in sorted(missing))
        pytest.exit(f"pointpilot_test is missing changesets: {names}. Run:\n  {MIGRATE_TEST_DB}", returncode=1)

    # Tests connect as pointpilot_admin, so they run with the API's grants, not the owner's.
    engine = create_engine(require_url(settings.test_database_url, "TEST_DATABASE_URL"))
    yield engine
    engine.dispose()


@pytest.fixture
def db(app_engine: Engine) -> Iterator[Session]:
    """A session whose work is rolled back after each test, so tests never see each other's rows."""
    with app_engine.connect() as connection:
        transaction = connection.begin()
        # commit() and rollback() inside a test act on a savepoint, never on the outer transaction.
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        yield session
        session.close()
        transaction.rollback()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    """The API, with every route's get_db swapped for the test's rolled-back session."""
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
