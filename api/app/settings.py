"""Typed configuration, read from environment variables or api/.env."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# api/.env, found relative to this file so it loads no matter which folder you run from.
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # The API connects as pointpilot_admin, which has no UPDATE or DELETE on ledger_events.
    database_url: str

    # pointpilot_test, read only by pytest, so the API starts without them.
    test_database_url: str | None = None
    # As pointpilot_owner, which owns the schema: to read databasechangelog and build the drift test's copy.
    # Liquibase itself connects through docker-compose.yml, not these settings.
    test_migration_database_url: str | None = None


settings = Settings()
