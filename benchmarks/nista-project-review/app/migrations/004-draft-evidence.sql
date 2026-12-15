-- Applied once, in file order, by the application's migration runner. Existing draft payloads are untouched.
BEGIN IMMEDIATE;
ALTER TABLE drafts ADD COLUMN evidence_manifest_sha256 TEXT;
CREATE TABLE IF NOT EXISTS draft_evidence (
  draft_id TEXT NOT NULL REFERENCES drafts(draft_id), evidence_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL CHECK(ordinal>=0), record_key TEXT NOT NULL,
  source_column TEXT NOT NULL, source_revision TEXT NOT NULL,
  quote_en TEXT NOT NULL, quote_sha256 TEXT NOT NULL, payload_json TEXT NOT NULL,
  PRIMARY KEY(draft_id,evidence_id), UNIQUE(draft_id,ordinal));
PRAGMA user_version=4;
COMMIT;
