--liquibase formatted sql

-- Ported from Alembic revision f7c0b1f3c2d4 (account balances view, programs.kind allows other).

--changeset stanley:002-account-balances-view
-- A plain view, so a balance is always the current sum of the ledger, with no refresh step.
-- LEFT JOIN so an account with no events yet shows 0 instead of being missing.
-- SUM of BIGINT returns NUMERIC in Postgres, so cast back to keep points a BIGINT.
CREATE VIEW account_balances AS
SELECT
    accounts.id AS account_id,
    COALESCE(SUM(ledger_events.points), 0)::BIGINT AS points
FROM accounts
LEFT JOIN ledger_events ON ledger_events.account_id = accounts.id
GROUP BY accounts.id;

-- A view has its own grants. Read-only, like everything derived from the ledger.
GRANT SELECT ON account_balances TO pointpilot_admin;

-- Postgres cannot edit a CHECK expression in place, so drop it and add it back.
ALTER TABLE programs DROP CONSTRAINT ck_programs_kind;
ALTER TABLE programs ADD CONSTRAINT ck_programs_kind CHECK (kind IN ('bank', 'hotel', 'airline', 'other'));

-- Reverse order. The CHECK rollback fails if any program has kind 'other'; change or remove those rows first.
-- Dropping the view drops its grant with it.
--rollback ALTER TABLE programs DROP CONSTRAINT ck_programs_kind;
--rollback ALTER TABLE programs ADD CONSTRAINT ck_programs_kind CHECK (kind IN ('bank', 'hotel', 'airline'));
--rollback DROP VIEW account_balances;
