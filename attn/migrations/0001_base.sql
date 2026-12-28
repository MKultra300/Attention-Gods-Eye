-- Base schema. Times are UTC epoch milliseconds. Money is integer micro-units.
CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT NOT NULL) STRICT;

-- identity and authority ------------------------------------------------------------------
CREATE TABLE workspace(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, tz TEXT NOT NULL, created_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1) STRICT;
CREATE TABLE principal(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN('human','service')), name TEXT NOT NULL,
  login TEXT UNIQUE, pw_salt BLOB, pw_hash BLOB, created_at INTEGER NOT NULL, disabled_at INTEGER,
  fails INTEGER NOT NULL DEFAULT 0, locked_until INTEGER NOT NULL DEFAULT 0) STRICT;
CREATE TABLE membership(
  workspace_id TEXT NOT NULL REFERENCES workspace(id), principal_id TEXT NOT NULL REFERENCES principal(id),
  role TEXT NOT NULL CHECK(role IN('owner','operator','reviewer','readonly','service')),
  langs TEXT NOT NULL DEFAULT '[]', PRIMARY KEY(workspace_id, principal_id)) STRICT;
CREATE TABLE session(
  id_hash TEXT PRIMARY KEY, principal_id TEXT NOT NULL REFERENCES principal(id), csrf TEXT NOT NULL,
  device TEXT NOT NULL, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, last_seen INTEGER NOT NULL,
  stepup_until INTEGER NOT NULL DEFAULT 0, revoked_at INTEGER) STRICT;
CREATE INDEX session_principal ON session(principal_id);
CREATE TABLE owner_key(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspace(id), principal_id TEXT NOT NULL,
  public TEXT NOT NULL, salt TEXT NOT NULL, kdf TEXT NOT NULL, created_at INTEGER NOT NULL, retired_at INTEGER) STRICT;
CREATE TABLE grant_(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspace(id), principal_id TEXT NOT NULL,
  action TEXT NOT NULL, account_id TEXT NOT NULL, doc TEXT NOT NULL, signature TEXT NOT NULL,
  epoch INTEGER NOT NULL, starts_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
  issued_at INTEGER NOT NULL, revoked_at INTEGER, revoke_reason TEXT) STRICT;
CREATE INDEX grant_lookup ON grant_(workspace_id, principal_id, action);

-- append-only decisions, and the feed screens follow ----------------------------------------
CREATE TABLE audit(
  seq INTEGER PRIMARY KEY, at INTEGER NOT NULL, workspace_id TEXT, actor TEXT NOT NULL, action TEXT NOT NULL,
  ref TEXT NOT NULL, body TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL) STRICT;
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT,'audit is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT,'audit is append-only'); END;
CREATE TABLE event(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, workspace_id TEXT, topic TEXT NOT NULL,
  ref TEXT NOT NULL, body TEXT NOT NULL) STRICT;

-- stop ----------------------------------------------------------------------------------------
CREATE TABLE stop_state(
  scope TEXT PRIMARY KEY, epoch INTEGER NOT NULL, stopped INTEGER NOT NULL, received_at INTEGER NOT NULL,
  committed_at INTEGER NOT NULL, actor TEXT NOT NULL, device TEXT NOT NULL, reason TEXT NOT NULL) STRICT;
CREATE TABLE stop_event(
  id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, epoch INTEGER NOT NULL, stopped INTEGER NOT NULL,
  received_at INTEGER NOT NULL, committed_at INTEGER NOT NULL, actor TEXT NOT NULL, device TEXT NOT NULL,
  reason TEXT NOT NULL) STRICT;

-- money ---------------------------------------------------------------------------------------
CREATE TABLE budget(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspace(id), name TEXT NOT NULL,
  currency TEXT NOT NULL, limit_micro INTEGER NOT NULL CHECK(limit_micro>=0), starts_at INTEGER NOT NULL,
  ends_at INTEGER NOT NULL, frozen_reason TEXT, version INTEGER NOT NULL DEFAULT 1, UNIQUE(workspace_id,name)) STRICT;
CREATE TABLE reservation(
  id TEXT PRIMARY KEY, budget_id TEXT NOT NULL REFERENCES budget(id), op_key TEXT NOT NULL UNIQUE,
  purpose TEXT NOT NULL, max_micro INTEGER, state TEXT NOT NULL CHECK(state IN('reserved','held','settled','released')),
  actual_micro INTEGER, reason TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
  CHECK(state<>'reserved' OR max_micro IS NOT NULL)) STRICT;
CREATE INDEX reservation_budget ON reservation(budget_id,state);
CREATE TABLE money(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, dedupe TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN('estimate','actual','credit','late_bill','shared','revenue','overhead')),
  micro INTEGER NOT NULL, currency TEXT NOT NULL, ref_kind TEXT NOT NULL, ref TEXT NOT NULL, budget_id TEXT,
  event_at INTEGER NOT NULL, arrived_at INTEGER NOT NULL, mode TEXT NOT NULL DEFAULT 'live', note TEXT NOT NULL DEFAULT '',
  UNIQUE(workspace_id,dedupe)) STRICT;

-- durable work ----------------------------------------------------------------------------------
CREATE TABLE job(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL UNIQUE, payload TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN('queued','leased','done','failed','held','cancelled')),
  priority INTEGER NOT NULL DEFAULT 50, not_before INTEGER NOT NULL DEFAULT 0, retries INTEGER NOT NULL DEFAULT 0,
  max_retries INTEGER NOT NULL DEFAULT 3, lease_owner TEXT, lease_until INTEGER, fence INTEGER NOT NULL DEFAULT 0,
  result TEXT, error_kind TEXT, error TEXT, cause_key TEXT, trace_id TEXT, feature_id TEXT,
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL) STRICT;
CREATE INDEX job_ready ON job(state,not_before,priority);
CREATE TABLE job_event(
  job_id TEXT NOT NULL REFERENCES job(id), seq INTEGER NOT NULL, at INTEGER NOT NULL, kind TEXT NOT NULL,
  detail TEXT NOT NULL, PRIMARY KEY(job_id,seq)) STRICT;
CREATE TABLE schedule(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL, every_ms INTEGER NOT NULL CHECK(every_ms>0),
  anchor_ms INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1, starts_at INTEGER NOT NULL,
  catchup_max INTEGER NOT NULL DEFAULT 24, payload TEXT NOT NULL DEFAULT '{}', version INTEGER NOT NULL DEFAULT 1,
  UNIQUE(workspace_id,kind)) STRICT;
CREATE TABLE slot(
  schedule_id TEXT NOT NULL REFERENCES schedule(id), slot_at INTEGER NOT NULL,
  state TEXT NOT NULL CHECK(state IN('due','running','ok','partial','failed','missed')),
  start_kind TEXT CHECK(start_kind IN('on_time','late','catch_up')), started_at INTEGER, finished_at INTEGER,
  clock TEXT NOT NULL CHECK(clock IN('real','accelerated')), job_id TEXT, detail TEXT NOT NULL DEFAULT '{}',
  PRIMARY KEY(schedule_id,slot_at)) STRICT;
CREATE TABLE heartbeat(
  name TEXT PRIMARY KEY, kind TEXT NOT NULL, pid INTEGER NOT NULL, at INTEGER NOT NULL, every_ms INTEGER NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}') STRICT;
CREATE TABLE incident(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, cause_key TEXT NOT NULL, title TEXT NOT NULL, severity TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN('open','recovering','resolved')), owner TEXT NOT NULL, next_action TEXT NOT NULL,
  detected_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, resolved_at INTEGER, detail TEXT NOT NULL DEFAULT '{}') STRICT;
CREATE UNIQUE INDEX incident_open ON incident(workspace_id,cause_key) WHERE state<>'resolved';
CREATE TABLE incident_job(
  incident_id TEXT NOT NULL REFERENCES incident(id), job_id TEXT NOT NULL REFERENCES job(id),
  PRIMARY KEY(incident_id,job_id)) STRICT;
CREATE TABLE alert(
  id TEXT PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incident(id), route TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN('pending','sent','failed','no_route')), attempts INTEGER NOT NULL DEFAULT 0,
  at INTEGER NOT NULL, sent_at INTEGER, detail TEXT NOT NULL DEFAULT '', UNIQUE(incident_id,route)) STRICT;
CREATE TABLE inbox(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, dedupe TEXT NOT NULL, kind TEXT NOT NULL, ref_kind TEXT NOT NULL,
  ref TEXT NOT NULL, title TEXT NOT NULL, cause TEXT NOT NULL, impact TEXT NOT NULL, next_action TEXT NOT NULL,
  severity TEXT NOT NULL DEFAULT 'normal', deadline INTEGER, cost_micro INTEGER, opened_at INTEGER NOT NULL,
  resolved_at INTEGER, resolution TEXT, resolved_by TEXT) STRICT;
CREATE UNIQUE INDEX inbox_open ON inbox(workspace_id,dedupe) WHERE resolved_at IS NULL;

-- sources, rights and records ----------------------------------------------------------------------
CREATE TABLE source(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, key TEXT NOT NULL, name TEXT NOT NULL, platform TEXT NOT NULL,
  kind TEXT NOT NULL, adapter TEXT NOT NULL, url TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, vault_key TEXT NOT NULL,
  fresh_ms INTEGER NOT NULL, last_ok_at INTEGER, last_event_at INTEGER, status TEXT NOT NULL DEFAULT 'new',
  status_detail TEXT NOT NULL DEFAULT '', revoked_at INTEGER, version INTEGER NOT NULL DEFAULT 1, UNIQUE(workspace_id,key)) STRICT;
CREATE TABLE right_(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, subject_kind TEXT NOT NULL, subject TEXT NOT NULL,
  account_id TEXT NOT NULL DEFAULT '*', market TEXT NOT NULL DEFAULT '*',
  use TEXT NOT NULL CHECK(use IN('access','storage','analysis','rendering','scheduling','publishing','analytics')),
  status TEXT NOT NULL CHECK(status IN('allowed','conditional','denied','unknown')), conditions TEXT NOT NULL DEFAULT '',
  terms_url TEXT NOT NULL DEFAULT '', basis TEXT NOT NULL DEFAULT '', checked_at INTEGER NOT NULL, recheck_at INTEGER,
  expires_at INTEGER, confirmed_by TEXT, version INTEGER NOT NULL DEFAULT 1,
  UNIQUE(workspace_id,subject_kind,subject,account_id,market,use)) STRICT;
CREATE TABLE record(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES source(id), external_id TEXT NOT NULL,
  revision INTEGER NOT NULL, event_at INTEGER NOT NULL, arrived_at INTEGER NOT NULL, sealed BLOB, vault_key TEXT NOT NULL,
  mac TEXT NOT NULL, delete_by INTEGER, superseded_by TEXT, late INTEGER NOT NULL DEFAULT 0, purged_at INTEGER,
  purge_reason TEXT, UNIQUE(source_id,external_id,revision)) STRICT;
CREATE INDEX record_due ON record(delete_by) WHERE purged_at IS NULL;
CREATE TABLE tombstone(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, vault_key TEXT,
  reason TEXT NOT NULL, at INTEGER NOT NULL) STRICT;
CREATE TABLE fetch(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, source_id TEXT NOT NULL, slot_at INTEGER NOT NULL,
  started_at INTEGER NOT NULL, finished_at INTEGER, state TEXT NOT NULL, expected INTEGER, got INTEGER, items INTEGER,
  detail TEXT NOT NULL DEFAULT '') STRICT;
CREATE TABLE topic_hour(
  workspace_id TEXT NOT NULL, source_id TEXT NOT NULL, hour INTEGER NOT NULL, lang TEXT NOT NULL, key TEXT NOT NULL,
  category TEXT NOT NULL, articles INTEGER NOT NULL, domains INTEGER NOT NULL, first_at INTEGER NOT NULL,
  sample TEXT NOT NULL, PRIMARY KEY(workspace_id,source_id,hour,lang,key)) STRICT, WITHOUT ROWID;
CREATE TABLE coverage_hour(
  workspace_id TEXT NOT NULL, source_id TEXT NOT NULL, hour INTEGER NOT NULL, state TEXT NOT NULL, expected INTEGER NOT NULL,
  got INTEGER NOT NULL, items INTEGER NOT NULL, langs TEXT NOT NULL DEFAULT '{}', how TEXT NOT NULL DEFAULT 'live',
  at INTEGER NOT NULL, PRIMARY KEY(workspace_id,source_id,hour)) STRICT, WITHOUT ROWID;
CREATE TABLE opportunity(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, slot_at INTEGER NOT NULL, window TEXT NOT NULL, platform TEXT NOT NULL,
  category TEXT NOT NULL, lang TEXT NOT NULL, market TEXT NOT NULL, rank INTEGER NOT NULL, key TEXT NOT NULL,
  title TEXT NOT NULL, score REAL NOT NULL, why TEXT NOT NULL, coverage TEXT NOT NULL, event_at INTEGER, expires_at INTEGER,
  state TEXT NOT NULL DEFAULT 'open', story_id TEXT, created_at INTEGER NOT NULL,
  UNIQUE(workspace_id,slot_at,window,platform,category,lang,market,key)) STRICT;

-- stories, claims, assets, editions --------------------------------------------------------------------
CREATE TABLE story(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, slug TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  category TEXT NOT NULL, angle TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL
    CHECK(state IN('draft','verified','held','expired','withdrawn')), hold_reason TEXT, event_at INTEGER, expires_at INTEGER,
  trace_id TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  UNIQUE(workspace_id,slug)) STRICT;
CREATE TABLE claim(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, key TEXT NOT NULL, text TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN('observation','prediction','hypothesis','derived')), value TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN('supported','disputed','refuted','unverified','withdrawn')),
  resolution TEXT NOT NULL DEFAULT '', expires_at INTEGER, revision INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, UNIQUE(workspace_id,key)) STRICT;
CREATE TABLE claim_history(
  claim_id TEXT NOT NULL, revision INTEGER NOT NULL, at INTEGER NOT NULL, value TEXT NOT NULL, status TEXT NOT NULL,
  resolution TEXT NOT NULL, actor TEXT NOT NULL, PRIMARY KEY(claim_id,revision)) STRICT;
CREATE TABLE story_claim(
  story_id TEXT NOT NULL REFERENCES story(id), claim_id TEXT NOT NULL REFERENCES claim(id),
  PRIMARY KEY(story_id,claim_id)) STRICT;
CREATE TABLE evidence(
  id TEXT PRIMARY KEY, claim_id TEXT NOT NULL REFERENCES claim(id), claim_revision INTEGER NOT NULL, source_id TEXT,
  record_id TEXT, url TEXT NOT NULL, locator TEXT NOT NULL DEFAULT '', stance TEXT NOT NULL
    CHECK(stance IN('supports','contradicts','context')), origin TEXT NOT NULL, value TEXT NOT NULL,
  method TEXT NOT NULL, retrieved_at INTEGER NOT NULL, event_at INTEGER, sha256 TEXT NOT NULL) STRICT;
CREATE TABLE consent(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, subject TEXT NOT NULL, scope TEXT NOT NULL, granted_at INTEGER NOT NULL,
  expires_at INTEGER, withdrawn_at INTEGER, evidence TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1) STRICT;
CREATE TABLE asset(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, key TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  origin TEXT NOT NULL CHECK(origin IN('original','public_domain','licensed','generated','lead_only')),
  creator TEXT NOT NULL, licence TEXT NOT NULL, licence_url TEXT NOT NULL DEFAULT '', territory TEXT NOT NULL DEFAULT '*',
  attribution TEXT NOT NULL DEFAULT '', disclosure TEXT NOT NULL DEFAULT '', consent_id TEXT, needs_consent INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL CHECK(status IN('cleared','conditional','blocked')), conditions TEXT NOT NULL DEFAULT '',
  sha256 TEXT NOT NULL DEFAULT '', generation TEXT NOT NULL DEFAULT '{}', expires_at INTEGER, version INTEGER NOT NULL DEFAULT 1,
  UNIQUE(workspace_id,key)) STRICT;
CREATE TABLE edition(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, story_id TEXT NOT NULL REFERENCES story(id), lang TEXT NOT NULL,
  revision INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN('draft','queued','rendering','held','review','approved',
    'superseded','withdrawn','failed')), script TEXT NOT NULL, meta TEXT NOT NULL, digest TEXT, files TEXT NOT NULL DEFAULT '{}',
  qc TEXT NOT NULL DEFAULT '{}', hold_reason TEXT, duration_ms INTEGER, render_ms INTEGER, voice TEXT NOT NULL,
  supersedes TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  UNIQUE(story_id,lang,revision)) STRICT;
CREATE TABLE edition_dep(
  edition_id TEXT NOT NULL REFERENCES edition(id), kind TEXT NOT NULL, ref TEXT NOT NULL, ref_revision INTEGER NOT NULL,
  PRIMARY KEY(edition_id,kind,ref)) STRICT;
CREATE INDEX dep_ref ON edition_dep(kind,ref);
CREATE TABLE review(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, edition_id TEXT NOT NULL, digest TEXT NOT NULL, reviewer TEXT NOT NULL,
  reviewer_kind TEXT NOT NULL CHECK(reviewer_kind IN('human','machine')), lang TEXT NOT NULL, verdict TEXT NOT NULL,
  scores TEXT NOT NULL, note TEXT NOT NULL, at INTEGER NOT NULL) STRICT;
CREATE TABLE approval(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, edition_id TEXT NOT NULL, digest TEXT NOT NULL, account_id TEXT NOT NULL,
  visibility TEXT NOT NULL, policy TEXT NOT NULL, by_principal TEXT NOT NULL, at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
  revoked_at INTEGER, revoke_reason TEXT) STRICT;

-- destinations and outside writes ------------------------------------------------------------------------
CREATE TABLE account(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, platform TEXT NOT NULL, label TEXT NOT NULL, environment TEXT NOT NULL
    CHECK(environment IN('live','test')), adapter TEXT NOT NULL, endpoint TEXT NOT NULL DEFAULT '', external_id TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK(status IN('not_connected','connected','revoked','blocked')), status_detail TEXT NOT NULL DEFAULT '',
  mode TEXT NOT NULL DEFAULT 'review' CHECK(mode IN('observe','review','autopilot')), langs TEXT NOT NULL DEFAULT '[]',
  market TEXT NOT NULL DEFAULT '*', tz TEXT NOT NULL DEFAULT 'UTC', quiet TEXT NOT NULL DEFAULT '[]',
  spacing_ms INTEGER NOT NULL DEFAULT 14400000, daily_cap INTEGER NOT NULL DEFAULT 3, visibility_max TEXT NOT NULL DEFAULT 'private',
  secret TEXT NOT NULL DEFAULT '', consent_id TEXT, created_at INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1) STRICT;
CREATE TABLE op(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN('publish','withdraw')),
  edition_id TEXT NOT NULL, digest TEXT NOT NULL, account_id TEXT NOT NULL REFERENCES account(id), visibility TEXT NOT NULL,
  publish_at INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN('planned','held','dispatching','unknown','uploaded',
    'processing','scheduled','private','unlisted','public','failed','cancelled','withdrawn')),
  hold_reason TEXT, attempts INTEGER NOT NULL DEFAULT 0, fence INTEGER NOT NULL DEFAULT 0, stop_epochs TEXT NOT NULL DEFAULT '{}',
  session_ref TEXT, provider_ref TEXT, observed TEXT NOT NULL DEFAULT '{}', gate TEXT NOT NULL DEFAULT '{}', trace_id TEXT,
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, dispatched_at INTEGER, confirmed_at INTEGER,
  replaces TEXT) STRICT;
CREATE UNIQUE INDEX op_once ON op(account_id,edition_id,kind) WHERE state NOT IN('failed','cancelled');
CREATE INDEX op_state ON op(state,publish_at);
CREATE TABLE op_event(
  op_id TEXT NOT NULL REFERENCES op(id), seq INTEGER NOT NULL, at INTEGER NOT NULL, from_state TEXT NOT NULL,
  to_state TEXT NOT NULL, detail TEXT NOT NULL, PRIMARY KEY(op_id,seq)) STRICT;
CREATE TABLE receipt(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, op_id TEXT NOT NULL REFERENCES op(id), at INTEGER NOT NULL, kind TEXT NOT NULL,
  environment TEXT NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL) STRICT;
CREATE TABLE recall(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, cause_kind TEXT NOT NULL, cause_ref TEXT NOT NULL, reason TEXT NOT NULL,
  opened_at INTEGER NOT NULL, closed_at INTEGER, items TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1) STRICT;

-- learning ------------------------------------------------------------------------------------------------
CREATE TABLE metric(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, op_id TEXT NOT NULL, name TEXT NOT NULL, value REAL NOT NULL,
  event_at INTEGER NOT NULL, arrived_at INTEGER NOT NULL, revision INTEGER NOT NULL, mode TEXT NOT NULL, delete_by INTEGER,
  UNIQUE(op_id,name,event_at,revision)) STRICT;
CREATE TABLE forecast(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, slot_at INTEGER NOT NULL, frozen_at INTEGER NOT NULL, method TEXT NOT NULL,
  definition TEXT NOT NULL, pool_sha TEXT NOT NULL, pool_size INTEGER NOT NULL, picks TEXT NOT NULL, baseline TEXT NOT NULL,
  sha256 TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN('live','historical')), evaluated_at INTEGER, outcome TEXT,
  UNIQUE(workspace_id,slot_at,method,mode)) STRICT;
CREATE TABLE experiment(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, hypothesis TEXT NOT NULL, variable TEXT NOT NULL, plan TEXT NOT NULL,
  plan_sha TEXT NOT NULL, state TEXT NOT NULL, approved_by TEXT, started_at INTEGER, ended_at INTEGER, result TEXT,
  created_at INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1) STRICT;
CREATE TABLE touch(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, principal_id TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL,
  at INTEGER NOT NULL, spent_ms INTEGER NOT NULL DEFAULT 0) STRICT;

-- changing the software --------------------------------------------------------------------------------------
CREATE TABLE setting(
  workspace_id TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL, version INTEGER NOT NULL, updated_by TEXT NOT NULL,
  updated_at INTEGER NOT NULL, PRIMARY KEY(workspace_id,k)) STRICT;
CREATE TABLE workflow(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, name TEXT NOT NULL, version INTEGER NOT NULL, graph TEXT NOT NULL,
  sha256 TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN('draft','active','retired')), note TEXT NOT NULL,
  created_by TEXT NOT NULL, created_at INTEGER NOT NULL, activated_at INTEGER, UNIQUE(workspace_id,name,version)) STRICT;
CREATE TABLE change_(
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN('config','patch','upgrade','feature')),
  title TEXT NOT NULL, request TEXT NOT NULL, state TEXT NOT NULL, base TEXT NOT NULL, package_sha TEXT, plan TEXT NOT NULL DEFAULT '{}',
  evidence TEXT NOT NULL DEFAULT '{}', approval TEXT, cost_cap_micro INTEGER NOT NULL DEFAULT 0, created_by TEXT NOT NULL,
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1) STRICT;
CREATE TABLE change_event(
  change_id TEXT NOT NULL REFERENCES change_(id), seq INTEGER NOT NULL, at INTEGER NOT NULL, actor TEXT NOT NULL,
  kind TEXT NOT NULL, detail TEXT NOT NULL, PRIMARY KEY(change_id,seq)) STRICT;
CREATE TABLE feature(
  workspace_id TEXT NOT NULL, id TEXT NOT NULL, version TEXT NOT NULL, package_sha TEXT NOT NULL, previous_sha TEXT,
  state TEXT NOT NULL CHECK(state IN('trial','limited','enabled','disabled','removed')), grants TEXT NOT NULL, scope TEXT NOT NULL,
  installed_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, PRIMARY KEY(workspace_id,id)) STRICT;
CREATE TABLE feature_kv(
  workspace_id TEXT NOT NULL, feature_id TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL, updated_at INTEGER NOT NULL,
  PRIMARY KEY(workspace_id,feature_id,k)) STRICT;
CREATE TABLE proof(
  id TEXT PRIMARY KEY, check_id TEXT NOT NULL, part TEXT NOT NULL, mode TEXT NOT NULL, result TEXT NOT NULL, at INTEGER NOT NULL,
  expires_at INTEGER, binding TEXT NOT NULL, detail TEXT NOT NULL, sha256 TEXT NOT NULL) STRICT;
