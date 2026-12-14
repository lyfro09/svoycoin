CREATE TABLE giveaways (
    message_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    host_id INTEGER NOT NULL,
    prize TEXT NOT NULL,
    slots INTEGER NOT NULL CHECK (slots BETWEEN 1 AND 75),
    started INTEGER NOT NULL,
    ends INTEGER NOT NULL CHECK (ends > started),
    round_no INTEGER NOT NULL DEFAULT 0,
    next_update INTEGER,
    deleted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX giveaways_due ON giveaways (next_update) WHERE next_update IS NOT NULL;

CREATE TABLE giveaway_entries (
    message_id INTEGER NOT NULL REFERENCES giveaways(message_id),
    user_id INTEGER NOT NULL,
    PRIMARY KEY (message_id, user_id)
);

CREATE TABLE giveaway_rounds (
    message_id INTEGER NOT NULL REFERENCES giveaways(message_id),
    round_no INTEGER NOT NULL,
    drawn_at INTEGER NOT NULL,
    request_id INTEGER UNIQUE,
    winners TEXT NOT NULL,
    PRIMARY KEY (message_id, round_no)
);
