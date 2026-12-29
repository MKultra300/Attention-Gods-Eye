-- What a network that the app serves costs, in millionths of a US dollar: for each post (the paid door of X), and for each month (a paid plan of Buffer, Zapier or
-- another service). Zero means that it costs nothing. `platform` says which network a row serves, `adapter` says through which door.
ALTER TABLE account ADD COLUMN per_post INTEGER NOT NULL DEFAULT 0;
ALTER TABLE account ADD COLUMN per_month INTEGER NOT NULL DEFAULT 0;
