
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, department TEXT NOT NULL,
  task_type TEXT NOT NULL, owner_role TEXT NOT NULL, reviewer_role TEXT NOT NULL,
  payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
  state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
  timeout_s REAL NOT NULL, assigned_to TEXT, lease_expires REAL,
  result_json TEXT, result_sha256 TEXT, reviewer TEXT, review_json TEXT, last_error TEXT,
  created_by TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS dependencies (task_id TEXT NOT NULL, depends_on TEXT NOT NULL,
  PRIMARY KEY (task_id, depends_on));
CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, task_id TEXT,
  actor TEXT NOT NULL, kind TEXT NOT NULL, detail_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, at REAL NOT NULL, sender TEXT NOT NULL,
  recipient TEXT NOT NULL, task_id TEXT, kind TEXT NOT NULL, body_json TEXT NOT NULL, body_sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS workers (name TEXT PRIMARY KEY, role TEXT NOT NULL, department TEXT NOT NULL,
  task_types_json TEXT NOT NULL, registered_at REAL NOT NULL, heartbeat_at REAL, state TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
  BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
  BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS messages_no_update BEFORE UPDATE ON messages
  BEGIN SELECT RAISE(ABORT, 'messages are append-only'); END;
CREATE TRIGGER IF NOT EXISTS messages_no_delete BEFORE DELETE ON messages
  BEGIN SELECT RAISE(ABORT, 'messages are append-only'); END;
