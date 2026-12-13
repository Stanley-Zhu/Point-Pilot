--liquibase formatted sql

--changeset stanley:005-one-not-closed-account-per-program
-- At most one account per program that isn't closed. Any status other than closed (a future
-- 'suspended', say) still holds the program, so only closing an account frees it for a new one.
-- Replaces 004's index, which counted only 'active' and would let a new account open beside
-- a suspended one.
-- Renamed from uq_accounts_program_id_active, since the name now describes what it enforces;
-- POST /accounts matches on the new name.
-- Today ck_accounts_status allows only 'active' and 'closed', so the two predicates select the
-- same rows and this cannot fail. Once another status exists, it fails if a program has two
-- accounts that aren't closed (e.g. one active, one suspended): close or fix those rows first.
DROP INDEX uq_accounts_program_id_active;
CREATE UNIQUE INDEX uq_accounts_program_id_not_closed ON accounts (program_id) WHERE status <> 'closed';

--rollback DROP INDEX uq_accounts_program_id_not_closed;
--rollback CREATE UNIQUE INDEX uq_accounts_program_id_active ON accounts (program_id) WHERE status = 'active';
