-- What went out as a link: which clip, where, who pressed and when. The clip itself stays where its maker put it.
CREATE TABLE share(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, hot_id TEXT NOT NULL, url TEXT NOT NULL, place TEXT NOT NULL, at INTEGER NOT NULL, by TEXT NOT NULL,
  platform TEXT NOT NULL, lang TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', creator TEXT NOT NULL DEFAULT '',
  UNIQUE(workspace_id,url,place)) STRICT;
CREATE INDEX share_at ON share(workspace_id,at);
-- What the person shares and skips, counted by language, subject, length and maker. Older choices fade.
CREATE TABLE taste(workspace_id TEXT NOT NULL, k TEXT NOT NULL, yes REAL NOT NULL, no REAL NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(workspace_id,k)) STRICT;
