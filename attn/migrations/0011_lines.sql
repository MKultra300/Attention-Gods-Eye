-- Networks that take the link of a clip from the app are destinations too: rows of `account` with the adapter telegram, discord, bluesky, mastodon or service.
-- What went there stands beside what a person shared, with what became of it. `said` is the address of the post, or the reason why there is none;
-- `sent_at` is the moment when it first left this computer.
ALTER TABLE share ADD COLUMN state TEXT NOT NULL DEFAULT 'opened' CHECK(state IN('opened','waiting','sending','sent','unclear','refused'));
ALTER TABLE share ADD COLUMN said TEXT NOT NULL DEFAULT '';
ALTER TABLE share ADD COLUMN sent_at INTEGER;
