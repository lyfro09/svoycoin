CREATE TABLE panel_settings (
    guild_id TEXT NOT NULL, bot TEXT NOT NULL, revision INTEGER NOT NULL,
    overrides TEXT NOT NULL, PRIMARY KEY (guild_id, bot)
);
CREATE TABLE panel_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id TEXT NOT NULL, bot TEXT NOT NULL,
    revision INTEGER NOT NULL, actor TEXT NOT NULL, created INTEGER NOT NULL,
    overrides TEXT NOT NULL, archived INTEGER
);
