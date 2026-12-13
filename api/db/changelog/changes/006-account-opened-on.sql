--liquibase formatted sql

--changeset stanley:006-account-opened-on
-- The date the account was opened at the program, not when it was added to Point Pilot.
-- Event dates are bounded by it (checked in the API, not here; see DECISIONS.md).
-- Existing rows are backfilled with 2026-12-13, Stanley's decision; a literal rather than
-- CURRENT_DATE, so every database gets the date DECISIONS.md records.
ALTER TABLE accounts ADD COLUMN opened_on DATE NOT NULL DEFAULT DATE '2026-12-13';
-- The default was only for the backfill. Without it, every writer must say when the account
-- opened, instead of silently storing the date it was entered.
ALTER TABLE accounts ALTER COLUMN opened_on DROP DEFAULT;

--rollback ALTER TABLE accounts DROP COLUMN opened_on;
