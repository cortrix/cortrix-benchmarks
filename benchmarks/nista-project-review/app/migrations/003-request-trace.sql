-- Append-only safe spans; never backfill historical executions.
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS request_events (
  event_id TEXT PRIMARY KEY, request_id TEXT NOT NULL, operation_id TEXT NOT NULL,
  layer TEXT NOT NULL, phase TEXT NOT NULL, occurred_at REAL NOT NULL,
  duration_ms INTEGER, error_code TEXT, source_versions TEXT NOT NULL, metadata TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS request_events_request ON request_events(request_id,occurred_at);
PRAGMA user_version=3;
COMMIT;
