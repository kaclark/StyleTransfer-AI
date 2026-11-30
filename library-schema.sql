-- Intentionally separate database: donated source/style images live here as BLOBs.
CREATE TABLE IF NOT EXISTS donated_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('base', 'style')),
    title TEXT NOT NULL,
    image BLOB NOT NULL,
    width INTEGER NOT NULL CHECK(width > 0),
    height INTEGER NOT NULL CHECK(height > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS donated_role ON donated_images(role, id DESC);
CREATE INDEX IF NOT EXISTS donated_owner ON donated_images(owner_id, id DESC);
PRAGMA user_version = 1;
