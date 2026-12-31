-- The first line of a post, when a model of Anthropic or OpenAI writes it. `words` stands with the clip and leaves with it: the line, the model, and the title for
-- which it was written. An empty line means that this model was asked and gave none that could be used. `hook` is the line that went out in place of the title.
ALTER TABLE hot ADD COLUMN words TEXT NOT NULL DEFAULT '{}';
ALTER TABLE share ADD COLUMN hook TEXT NOT NULL DEFAULT '';
