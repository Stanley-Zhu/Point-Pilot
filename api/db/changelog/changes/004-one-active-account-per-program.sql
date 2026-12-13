--liquibase formatted sql

--changeset stanley:004-one-active-account-per-program
-- At most one active account per program. Closed accounts don't count, so rejoining a program
-- opens a new account (new id, empty ledger) while the closed one keeps its history.
-- A partial unique index, since a UNIQUE constraint cannot have a WHERE clause.
-- Named uq_ rather than ix_ because it enforces uniqueness; POST /accounts matches on the name.
-- This fails if two active accounts already share a program: close or fix those rows first.
CREATE UNIQUE INDEX uq_accounts_program_id_active ON accounts (program_id) WHERE status = 'active';

--rollback DROP INDEX uq_accounts_program_id_active;
