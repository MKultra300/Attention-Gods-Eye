-- Every edition carries the trace id of its story, so one id leads from the source to the audience and the cost.
ALTER TABLE edition ADD COLUMN trace_id TEXT;
-- A practice workspace can never reach a live channel, and reviews made in it never count as human language reviews.
ALTER TABLE workspace ADD COLUMN practice INTEGER NOT NULL DEFAULT 0;
