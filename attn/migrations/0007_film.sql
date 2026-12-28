-- Recordings that finished clips are cut from. The recording itself lies in the folder "footage", outside the backup and for thirty days;
-- what was heard in it (a file under its digest) and the finished clips are kept like every other film.
CREATE TABLE film(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, asset_id TEXT NOT NULL REFERENCES asset(id), title TEXT NOT NULL, name TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '', bytes INTEGER NOT NULL DEFAULT 0, seconds REAL NOT NULL DEFAULT 0, lang TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL CHECK(state IN('fetching','listening','ready','failed','gone')),
  done REAL NOT NULL DEFAULT 0, step TEXT NOT NULL DEFAULT '', heard TEXT NOT NULL DEFAULT '', want TEXT NOT NULL DEFAULT '{}', why TEXT NOT NULL DEFAULT '',
  keep_until INTEGER NOT NULL, created_by TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1) STRICT;
CREATE INDEX film_new ON film(workspace_id,created_at);
CREATE INDEX film_file ON film(sha256);
