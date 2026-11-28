-- PAS worker SQLite schema (v1 §8 + notifications outbox).
-- Idempotent: safe to apply on every boot.
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS schema_version (
  version INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,            -- research | extract | generate
  question TEXT,
  status TEXT NOT NULL,          -- queued | running | done | failed
  stage TEXT,                    -- stages.Stage value
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  url TEXT,
  accessed_at TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  s3_key TEXT,
  domain TEXT,
  is_primary INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,
  filename TEXT NOT NULL,
  format TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,
  original_key TEXT NOT NULL,
  extracted_key TEXT,
  uploaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS records (
  id TEXT PRIMARY KEY,           -- record-<sha256(url + normalized title)>
  job_id TEXT REFERENCES jobs(id),
  kind TEXT NOT NULL,            -- scholarship | grant | resource
  title TEXT NOT NULL,
  sponsor TEXT,
  deadline TEXT,
  eligibility_json TEXT,
  amount TEXT,
  source_id TEXT REFERENCES sources(id),
  quote TEXT NOT NULL,
  status TEXT NOT NULL,          -- verified | flagged | dropped
  eligibility_decision TEXT,     -- yes | no | unknown
  eligibility_confidence REAL,
  flag_reason TEXT
);

CREATE TABLE IF NOT EXISTS artifacts (
  id TEXT PRIMARY KEY,
  job_id TEXT REFERENCES jobs(id),
  s3_key TEXT NOT NULL UNIQUE,   -- immutable keys; UNIQUE makes re-PUT a no-op
  kind TEXT NOT NULL,            -- pdf | docx | xlsx | png | json | md
  sha256 TEXT NOT NULL,
  bytes INTEGER NOT NULL,
  created_at TEXT NOT NULL
);

-- Side-effect outbox: insert pending BEFORE sending, mark sent after.
-- UNIQUE(job_id, channel) makes double-notify impossible.
CREATE TABLE IF NOT EXISTS notifications (
  id TEXT PRIMARY KEY,
  job_id TEXT REFERENCES jobs(id),
  channel TEXT NOT NULL,         -- slack | pushover | email
  status TEXT NOT NULL,          -- pending | sent | failed
  external_id TEXT,              -- e.g. Slack message ts
  created_at TEXT NOT NULL,
  sent_at TEXT,
  UNIQUE(job_id, channel)
);

-- Stage intermediates (planned queries, source texts, report markdown).
-- Values are JSON or raw text; sources texts move to S3 snapshots in phase 1b.
CREATE TABLE IF NOT EXISTS job_state (
  job_id TEXT REFERENCES jobs(id),
  key TEXT NOT NULL,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(job_id, key)
);

-- Chat history (worker-local; control plane maps chat->user for ownership).
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY,
  bot_id TEXT NOT NULL DEFAULT 'default',
  title TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conv_id TEXT REFERENCES conversations(id),
  role TEXT NOT NULL,            -- user | assistant | tool
  content TEXT NOT NULL,
  tool_name TEXT,                -- set on tool result messages
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id, id);

-- User-created bots. 'default' is code-defined and never stored here.
CREATE TABLE IF NOT EXISTS bots (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  instructions TEXT NOT NULL DEFAULT '',
  tools_json TEXT NOT NULL DEFAULT '[]',  -- allowlisted tool names, [] = all
  model TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

-- Agent task runs. jobs rows remain the run record (kind/goal in
-- kind/question); task_events is the human-readable activity stream.
CREATE TABLE IF NOT EXISTS task_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT REFERENCES jobs(id),
  kind TEXT NOT NULL,            -- thought | tool | result | message | usage
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_events_job ON task_events(job_id, id);

CREATE INDEX IF NOT EXISTS idx_records_job ON records(job_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_job ON artifacts(job_id);
CREATE INDEX IF NOT EXISTS idx_notifications_pending
  ON notifications(status) WHERE status = 'pending';
