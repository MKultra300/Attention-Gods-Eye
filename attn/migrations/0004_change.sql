-- Packages of added features. The file is a stored object, so every backup holds it; the row says what the file is.
CREATE TABLE package(
  digest TEXT PRIMARY KEY, kind TEXT NOT NULL, id TEXT NOT NULL, version TEXT NOT NULL, number INTEGER NOT NULL,
  file TEXT NOT NULL, doc TEXT NOT NULL, added_at INTEGER NOT NULL) STRICT;
-- A text change suggested by an added feature. A person decides; the feature cannot.
CREATE TABLE proposal(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, feature_id TEXT NOT NULL, edition_id TEXT NOT NULL,
  edition_version INTEGER NOT NULL, edits TEXT NOT NULL, reason TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN('open','accepted','declined','stale')), created_at INTEGER NOT NULL,
  decided_by TEXT, decided_at INTEGER) STRICT;
CREATE INDEX proposal_open ON proposal(workspace_id,state);
