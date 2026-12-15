--liquibase formatted sql

--changeset stanley:008-one-adjust-per-snapshot
-- At most one ledger event per snapshot: the reconciliation adjust that closed its gap.
-- record_snapshot writes at most one, and the snapshot list joins on snapshot_id assuming so;
-- this makes the database enforce it, so no writer (a future CSV import or email worker, say)
-- can attach a second adjust and double-count the gap. Postgres treats NULLs as distinct, so
-- the many events without a snapshot_id never conflict.
-- A UNIQUE constraint rather than a unique index, like uq_ledger_events_reverses_event_id:
-- indexes are only used where a WHERE clause is needed (004, 005). POST /snapshots matches on
-- the name. This fails if two events already share a snapshot_id: fix those rows first.
ALTER TABLE ledger_events ADD CONSTRAINT uq_ledger_events_snapshot_id UNIQUE (snapshot_id);

--rollback ALTER TABLE ledger_events DROP CONSTRAINT uq_ledger_events_snapshot_id;
