-- What the screens showed, kept for a week so that the time slider replays real history and never a reconstruction.
CREATE TABLE moment(
  workspace_id TEXT NOT NULL, at INTEGER NOT NULL, body BLOB NOT NULL, PRIMARY KEY(workspace_id, at)) STRICT, WITHOUT ROWID;
