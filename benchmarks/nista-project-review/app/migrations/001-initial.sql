-- Initial application schema v1. Use only for a new or schema-verified database.
-- The independent budget database is deliberately excluded.
PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS agent_runs (
          run_id TEXT PRIMARY KEY, record_key TEXT NOT NULL, question_id TEXT NOT NULL,
          backend TEXT NOT NULL, session_id TEXT, request_hash TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
          dataset_set_id TEXT NOT NULL, allowed_records TEXT NOT NULL, state TEXT NOT NULL,
          result_json TEXT, error_code TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
          duration_ms INTEGER, build_sha TEXT NOT NULL, worker_pid INTEGER);

CREATE TABLE IF NOT EXISTS dataset_sets (
          dataset_set_id TEXT PRIMARY KEY, revisions_json TEXT NOT NULL, published INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS drafts (
          draft_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES agent_runs, record_key TEXT NOT NULL,
          dataset_set_id TEXT NOT NULL, linked_record_keys TEXT NOT NULL, source_revisions TEXT NOT NULL,
          backend TEXT NOT NULL, session_id TEXT, content_json TEXT NOT NULL, evidence_json TEXT NOT NULL,
          version INTEGER NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
          idempotency_key TEXT NOT NULL UNIQUE, request_hash TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS financial_values (
          record_key TEXT NOT NULL REFERENCES project_snapshot, source_column TEXT NOT NULL,
          raw_value TEXT NOT NULL, decimal_text TEXT, value_status TEXT NOT NULL,
          unit TEXT NOT NULL, price_basis TEXT NOT NULL, basis_source TEXT NOT NULL,
          PRIMARY KEY(record_key,source_column));

CREATE TABLE IF NOT EXISTS ingest (
          record_key TEXT PRIMARY KEY REFERENCES project_snapshot, document_sha256 TEXT NOT NULL,
          task_id TEXT, document_id TEXT, state TEXT NOT NULL, last_error TEXT);

CREATE TABLE IF NOT EXISTS narrative_fields (
          record_key TEXT NOT NULL REFERENCES project_snapshot, source_column TEXT NOT NULL,
          verbatim_text TEXT NOT NULL, text_sha256 TEXT NOT NULL,
          PRIMARY KEY(record_key,source_column));

CREATE TABLE IF NOT EXISTS project_links (
          from_record TEXT NOT NULL, to_record TEXT NOT NULL, method TEXT NOT NULL,
          status TEXT NOT NULL, evidence TEXT NOT NULL, PRIMARY KEY(from_record,to_record));

CREATE TABLE IF NOT EXISTS project_snapshot (
          record_key TEXT PRIMARY KEY, project_key TEXT NOT NULL, external_id TEXT,
          report_year TEXT NOT NULL, source_revision TEXT NOT NULL, record_ordinal INTEGER NOT NULL,
          project_name TEXT NOT NULL, department TEXT NOT NULL, category TEXT NOT NULL,
          ipa_rating TEXT NOT NULL, sro_rating TEXT NOT NULL, snapshot_date TEXT NOT NULL,
          start_raw TEXT, end_raw TEXT, start_iso TEXT, end_iso TEXT, date_status_json TEXT,
          raw_row_json TEXT NOT NULL, namespace TEXT NOT NULL, document_sha256 TEXT NOT NULL,
          document_path TEXT NOT NULL, source_url TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS review_events (
          event_id TEXT PRIMARY KEY, run_id TEXT, record_key TEXT NOT NULL, event_type TEXT NOT NULL,
          occurred_at REAL NOT NULL, payload TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS run_evidence (
          run_id TEXT NOT NULL, evidence_id TEXT NOT NULL, payload TEXT NOT NULL,
          PRIMARY KEY(run_id,evidence_id));

CREATE TABLE IF NOT EXISTS run_facts (
          run_id TEXT NOT NULL, record_key TEXT NOT NULL, PRIMARY KEY(run_id,record_key));

CREATE TABLE IF NOT EXISTS tool_context (
          run_id TEXT PRIMARY KEY, token_sha TEXT NOT NULL, allowed_records TEXT NOT NULL,
          call_count INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, search_count INTEGER NOT NULL DEFAULT 0, retrieval_mode TEXT NOT NULL DEFAULT 'core');

CREATE TABLE IF NOT EXISTS tool_events (
          event_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, tool_name TEXT NOT NULL,
          args_sha TEXT NOT NULL, evidence_ids TEXT NOT NULL, duration_ms INTEGER,
          error TEXT, created_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS web_sessions (token_sha TEXT PRIMARY KEY, expires_at REAL NOT NULL);

PRAGMA user_version = 1;
COMMIT;
