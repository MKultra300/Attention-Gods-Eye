-- What is going viral, as the places themselves say it. A row is a lead: only what is free, or what a person brings, can become a clip.
-- Rows leave after days, with their small picture (folder "viral", outside the backup).
CREATE TABLE hot(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES source(id), platform TEXT NOT NULL, external_id TEXT NOT NULL,
  url TEXT NOT NULL, title TEXT NOT NULL, creator TEXT NOT NULL DEFAULT '', creator_url TEXT NOT NULL DEFAULT '', lang TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT 'other',
  seconds REAL NOT NULL DEFAULT 0, published_at INTEGER, reuse TEXT NOT NULL CHECK(reuse IN('free','check','yours','theirs')), note TEXT NOT NULL DEFAULT '',
  licence TEXT NOT NULL DEFAULT '{}', file TEXT NOT NULL DEFAULT '{}', numbers TEXT NOT NULL DEFAULT '{}', place TEXT NOT NULL DEFAULT '{}', picture TEXT NOT NULL DEFAULT '{}',
  film_id TEXT, about TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'seen' CHECK(state IN('seen','added','hidden')), added_by TEXT,
  first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL, delete_by INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  UNIQUE(workspace_id,platform,external_id)) STRICT;
CREATE INDEX hot_source ON hot(source_id,last_seen);
CREATE INDEX hot_film ON hot(film_id);
-- How often each film of a library was opened on one day, to see what is wanted more than usual.
CREATE TABLE hot_day(workspace_id TEXT NOT NULL, source TEXT NOT NULL, day INTEGER NOT NULL, views TEXT NOT NULL, PRIMARY KEY(workspace_id,source,day)) STRICT;
CREATE INDEX fetch_last ON fetch(source_id,started_at);
