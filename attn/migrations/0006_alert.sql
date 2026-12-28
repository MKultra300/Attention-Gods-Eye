-- What was told to whom while the app was closed. The rows before this version said only "pending" or "no route": nothing had ever been sent, so nothing true is lost.
DROP TABLE alert;
CREATE TABLE alert(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, route TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN('line','day','test')),
  ref TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN('pending','sent','failed','closed')),
  step INTEGER NOT NULL DEFAULT 0, told INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
  at INTEGER NOT NULL, next_at INTEGER NOT NULL DEFAULT 0, sent_at INTEGER, detail TEXT NOT NULL DEFAULT '',
  UNIQUE(route,ref)) STRICT;
-- An address stood here in the clear. It is a secret and belongs into the vault: the owner enters it once more.
DELETE FROM setting WHERE k='alert_routes';
