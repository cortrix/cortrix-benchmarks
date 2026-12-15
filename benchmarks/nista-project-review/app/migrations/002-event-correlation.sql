-- Apply once to the verified v1 application schema, with an offline backup.
-- NULL preserves the absence of identities that were not captured historically.
BEGIN IMMEDIATE;
ALTER TABLE tool_events ADD COLUMN tool_call_id TEXT;
ALTER TABLE agent_runs ADD COLUMN last_event_id TEXT;
ALTER TABLE review_events ADD COLUMN dataset_set_id TEXT;
PRAGMA user_version=2;
COMMIT;
