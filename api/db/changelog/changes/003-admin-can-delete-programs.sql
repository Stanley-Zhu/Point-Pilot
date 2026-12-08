--liquibase formatted sql

-- Ported from Alembic revision 3a9e5d71c0b2 (admin can delete programs).

--changeset stanley:003-admin-can-delete-programs
-- For DELETE /programs/{id}, to fix mistakes. A program with accounts still cannot be
-- deleted: fk_accounts_program_id_programs refuses, so no history is ever orphaned.
-- Accounts, snapshots, and ledger events stay undeletable.
GRANT DELETE ON programs TO pointpilot_admin;

--rollback REVOKE DELETE ON programs FROM pointpilot_admin;
