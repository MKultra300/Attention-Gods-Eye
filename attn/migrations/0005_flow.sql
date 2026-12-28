-- One row says what is made, in which voice and when; the routes and limits of a destination stay with the destination.
WITH k(kind,gap) AS (VALUES('storm',20),('quiet_sun',336),('moon',480),('sunrise',1440),('new_year',1440)),
  old AS (SELECT id ws,
    coalesce((SELECT v FROM setting WHERE workspace_id=workspace.id AND k='languages'),'["en"]') langs,
    coalesce((SELECT v FROM setting WHERE workspace_id=workspace.id AND k='stories_per_day'),'3') n,
    coalesce((SELECT v FROM setting WHERE workspace_id=workspace.id AND k='voices'),'{}') voices,
    coalesce((SELECT v FROM setting WHERE workspace_id=workspace.id AND k='language_ok'),'{}') ok,
    coalesce((SELECT v FROM setting WHERE workspace_id=workspace.id AND k='kind_gap_days'),'{}') gaps,
    coalesce((SELECT max(updated_at) FROM setting WHERE workspace_id=workspace.id),0) at FROM workspace)
INSERT INTO setting(workspace_id,k,v,version,updated_by,updated_at)
  SELECT ws,'flow',json_object('stories_per_day',json(n),'hours',json('["00:00","24:00"]'),
    'kinds',json((SELECT json_group_object(kind,json_object('gap_h',coalesce(CAST(json_extract(gaps,'$.'||kind)*24 AS INTEGER),gap),'langs',json(langs),'texts',json('{}'))) FROM k)),
    'langs',json((SELECT json_group_object(value,json_object('voice',coalesce(json_extract(voices,'$.'||value),'voice:house'),'every',json(iif(json_extract(ok,'$.'||value) IS NULL,'true','false')))) FROM json_each(langs))),
    'dests',json('{}')),1,'system',at FROM old;
DELETE FROM setting WHERE k IN('languages','stories_per_day','voices','language_ok','kind_gap_days');
-- A draft remembers which version it started from, so that a change made elsewhere meanwhile is never undone in silence.
ALTER TABLE workflow ADD COLUMN base TEXT NOT NULL DEFAULT '';
