CREATE TABLE wallets (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    balance INTEGER NOT NULL CHECK (typeof(balance) = 'integer' AND balance >= 0),
    daily_at INTEGER,
    PRIMARY KEY (guild_id, user_id)
);
CREATE INDEX wallet_ranking ON wallets (guild_id, balance DESC, user_id);

CREATE TABLE ledger (
    operation TEXT NOT NULL,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    delta INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (guild_id, operation),
    FOREIGN KEY (guild_id, user_id) REFERENCES wallets (guild_id, user_id)
);
CREATE TRIGGER ledger_no_update BEFORE UPDATE ON ledger
BEGIN
    SELECT RAISE(ABORT, 'ledger entries are immutable');
END;
CREATE TRIGGER ledger_no_delete BEFORE DELETE ON ledger
BEGIN
    SELECT RAISE(ABORT, 'ledger entries are immutable');
END;

CREATE TABLE profiles (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    frame TEXT NOT NULL DEFAULT 'acid',
    background TEXT NOT NULL DEFAULT 'graphite',
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE game_stats (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    game TEXT NOT NULL,
    played INTEGER NOT NULL,
    won INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id, game)
);

CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    stake INTEGER CHECK (stake IS NULL OR stake > 0),
    status TEXT NOT NULL CHECK (status IN ('screen', 'draft', 'active', 'spinning', 'finished')),
    version INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT '{}',
    result TEXT,
    expires_at INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX one_active_game ON sessions (guild_id, owner_id)
WHERE status IN ('active', 'spinning');
CREATE INDEX session_history ON sessions (guild_id, owner_id, status, updated_at DESC);
CREATE INDEX session_expiry ON sessions (status, expires_at);

CREATE TABLE marriages (
    guild_id INTEGER NOT NULL,
    id TEXT NOT NULL,
    married_at INTEGER NOT NULL,
    PRIMARY KEY (guild_id, id)
);
CREATE TABLE spouses (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    marriage_id TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id),
    FOREIGN KEY (guild_id, marriage_id) REFERENCES marriages (guild_id, id) ON DELETE CASCADE
);
CREATE INDEX spouses_pair ON spouses (guild_id, marriage_id);
CREATE TABLE proposals (
    session_id TEXT PRIMARY KEY REFERENCES sessions (id),
    guild_id INTEGER NOT NULL,
    proposer_id INTEGER NOT NULL,
    recipient_id INTEGER NOT NULL CHECK (recipient_id != proposer_id),
    status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'declined', 'expired', 'unavailable')),
    expires_at INTEGER NOT NULL,
    resolved_at INTEGER
);
