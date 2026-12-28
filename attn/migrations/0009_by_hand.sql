-- Posting by hand: a person posts the finished film from their own account. Two more states for a delivery:
--   ready  it is the person's turn; the text and the film are at hand
--   told   a person said that it is up; the platform has not confirmed it, so no screen may call it public
-- The list of states is part of the table, so the table is written anew, with everything that points to it.
CREATE TABLE op_event_9 AS SELECT * FROM op_event ORDER BY rowid;
CREATE TABLE receipt_9 AS SELECT * FROM receipt ORDER BY rowid;
CREATE TABLE op_9 AS SELECT * FROM op ORDER BY rowid;
DROP TABLE op_event;
DROP TABLE receipt;
DROP TABLE op;
CREATE TABLE op(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN('publish','withdraw')),
  edition_id TEXT NOT NULL, digest TEXT NOT NULL, account_id TEXT NOT NULL REFERENCES account(id), visibility TEXT NOT NULL,
  publish_at INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN('planned','held','ready','dispatching','unknown','uploaded',
    'processing','scheduled','told','private','unlisted','public','failed','cancelled','withdrawn')),
  hold_reason TEXT, attempts INTEGER NOT NULL DEFAULT 0, fence INTEGER NOT NULL DEFAULT 0, stop_epochs TEXT NOT NULL DEFAULT '{}',
  session_ref TEXT, provider_ref TEXT, observed TEXT NOT NULL DEFAULT '{}', gate TEXT NOT NULL DEFAULT '{}', trace_id TEXT,
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, dispatched_at INTEGER, confirmed_at INTEGER,
  replaces TEXT) STRICT;
INSERT INTO op SELECT * FROM op_9 ORDER BY rowid;
CREATE UNIQUE INDEX op_once ON op(account_id,edition_id,kind) WHERE state NOT IN('failed','cancelled');
CREATE INDEX op_state ON op(state,publish_at);
CREATE TABLE op_event(
  op_id TEXT NOT NULL REFERENCES op(id), seq INTEGER NOT NULL, at INTEGER NOT NULL, from_state TEXT NOT NULL,
  to_state TEXT NOT NULL, detail TEXT NOT NULL, PRIMARY KEY(op_id,seq)) STRICT;
INSERT INTO op_event SELECT * FROM op_event_9 ORDER BY rowid;
CREATE TABLE receipt(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, op_id TEXT NOT NULL REFERENCES op(id), at INTEGER NOT NULL, kind TEXT NOT NULL,
  environment TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL) STRICT;
INSERT INTO receipt SELECT * FROM receipt_9 ORDER BY rowid;
DROP TABLE op_event_9;
DROP TABLE receipt_9;
DROP TABLE op_9;
