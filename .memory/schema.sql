-- Memory MCP Server Schema
-- SQLite database for AI agent memory with FTS5 full-text search
--
-- Applied automatically on first run by memory_mcp.py
-- Stored in .memory/memory.db

-- Main memories table
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    entities TEXT NOT NULL DEFAULT '[]',   -- JSON array of entity names
    tags TEXT NOT NULL DEFAULT '[]',       -- JSON array of tags
    trust_score REAL NOT NULL DEFAULT 0.5, -- 0.0 to 1.0
    votes_up INTEGER NOT NULL DEFAULT 0,
    votes_down INTEGER NOT NULL DEFAULT 0,
    repo TEXT NOT NULL DEFAULT 'default',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- FTS5 virtual table for full-text search across content, entities, and tags
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    content,
    entities,
    tags,
    content='memories',
    content_rowid='id'
);

-- Trigger: keep FTS index in sync on INSERT
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, content, entities, tags)
    VALUES (new.id, new.content, new.entities, new.tags);
END;

-- Trigger: keep FTS index in sync on DELETE
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content, entities, tags)
    VALUES ('delete', old.id, old.content, old.entities, old.tags);
END;

-- Trigger: keep FTS index in sync on UPDATE
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content, entities, tags)
    VALUES ('delete', old.id, old.content, old.entities, old.tags);
    INSERT INTO memories_fts(rowid, content, entities, tags)
    VALUES (new.id, new.content, new.entities, new.tags);
END;

-- Index for entity lookups (JSON extraction via LIKE is sufficient for moderate data volumes)
CREATE INDEX IF NOT EXISTS idx_memories_entities ON memories(entities);
CREATE INDEX IF NOT EXISTS idx_memories_tags ON memories(tags);
CREATE INDEX IF NOT EXISTS idx_memories_repo ON memories(repo);
CREATE INDEX IF NOT EXISTS idx_memories_created ON memories(created_at);
