#!/usr/bin/env python3
"""
Memory MCP Server — Repo-native AI agent memory with FTS5 search, entity resolution,
and trust scoring.

Stores all data in .memory/memory.db (SQLite). Exposes 7 tools via MCP stdio transport.

Usage:
    python memory_mcp.py

Dependencies:
    mcp (pip install mcp)
    sqlite3 (Python stdlib)
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Resolve .memory/ relative to the repo root (where this script lives)
REPO_ROOT = Path(__file__).resolve().parent
MEMORY_DIR = REPO_ROOT / ".memory"
MEMORY_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = MEMORY_DIR / "memory.db"
SCHEMA_PATH = MEMORY_DIR / "schema.sql"

# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------


def get_db() -> sqlite3.Connection:
    """Return a connection to the memory database, applying schema on first open."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _apply_schema(conn)
    return conn


def _apply_schema(conn: sqlite3.Connection) -> None:
    """Apply schema.sql if the memories table does not yet exist."""
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='memories'"
    )
    if cur.fetchone() is None:
        schema_sql = SCHEMA_PATH.read_text()
        conn.executescript(schema_sql)
        conn.commit()


def _row_to_dict(row: sqlite3.Row) -> dict:
    """Convert a sqlite3.Row to a plain dict with parsed JSON fields."""
    d = dict(row)
    for field in ("entities", "tags"):
        try:
            d[field] = json.loads(d[field])
        except (json.JSONDecodeError, TypeError):
            d[field] = []
    return d


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

server = FastMCP(
    "memory",
    instructions="Repo-native memory server with FTS5 search, entity resolution, "
    "and trust scoring. Use tools to add, search, and reason over facts.",
)

# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@server.tool(
    description="Add a new memory fact. Returns the new memory ID."
)
def add_memory(
    content: str,
    entities: list[str] | None = None,
    tags: list[str] | None = None,
    repo: str = "default",
) -> dict:
    """Insert a memory with associated entities and tags."""
    entities_json = json.dumps(entities or [])
    tags_json = json.dumps(tags or [])

    conn = get_db()
    cur = conn.execute(
        "INSERT INTO memories (content, entities, tags, repo) VALUES (?, ?, ?, ?)",
        (content, entities_json, tags_json, repo),
    )
    conn.commit()
    memory_id = cur.lastrowid
    conn.close()

    return {"id": memory_id, "status": "added"}


@server.tool(
    description="Full-text search across memory content, entities, and tags. "
    "Returns ranked results."
)
def search_memory(
    query: str,
    limit: int = 10,
    repo: str | None = None,
) -> dict:
    """Search memories using FTS5. Optionally filter by repo."""
    conn = get_db()

    # FTS5 query — escape special chars and build MATCH expression
    safe_query = query.replace('"', '""')
    where_clause = ""
    params: list = [safe_query, limit]

    if repo:
        where_clause = "AND m.repo = ?"
        params.insert(1, repo)

    rows = conn.execute(
        f"""SELECT m.*
        FROM memories_fts f
        JOIN memories m ON m.id = f.rowid
        WHERE memories_fts MATCH ?
        {where_clause}
        ORDER BY rank
        LIMIT ?""",
        params,
    ).fetchall()

    conn.close()
    results = [_row_to_dict(r) for r in rows]
    return {"results": results, "count": len(results), "query": query}


@server.tool(
    description="Return all facts linked to a given entity."
)
def probe(entity: str) -> dict:
    """Find all memories that reference the given entity."""
    conn = get_db()
    # entities is stored as a JSON array string, use LIKE for matching
    rows = conn.execute(
        "SELECT * FROM memories WHERE entities LIKE ? ORDER BY created_at DESC",
        (f"%{entity}%",),
    ).fetchall()
    conn.close()
    results = [_row_to_dict(r) for r in rows]
    return {"entity": entity, "results": results, "count": len(results)}


@server.tool(
    description="Return facts that connect multiple entities (intersection)."
)
def reason(
    entities: list[str],
    repo: str | None = None,
) -> dict:
    """Find memories that reference ALL of the given entities."""
    conn = get_db()

    conditions = " AND ".join(["entities LIKE ?" for _ in entities])
    params: list = [f"%{e}%" for e in entities]

    if repo:
        conditions += " AND repo = ?"
        params.append(repo)

    rows = conn.execute(
        f"SELECT * FROM memories WHERE {conditions} ORDER BY trust_score DESC",
        params,
    ).fetchall()
    conn.close()
    results = [_row_to_dict(r) for r in rows]
    return {"entities": entities, "results": results, "count": len(results)}


@server.tool(
    description="Rate a fact's trustworthiness. Vote +1 (confirm) or -1 (refute). "
    "Returns updated trust score."
)
def rate_fact(memory_id: int, vote: int) -> dict:
    """Adjust the trust score of a memory based on a vote."""
    if vote not in (1, -1):
        return {"error": "vote must be 1 (confirm) or -1 (refute)"}

    conn = get_db()
    row = conn.execute(
        "SELECT votes_up, votes_down, trust_score FROM memories WHERE id = ?",
        (memory_id,),
    ).fetchone()

    if row is None:
        conn.close()
        return {"error": f"memory {memory_id} not found"}

    votes_up = row["votes_up"]
    votes_down = row["votes_down"]

    if vote == 1:
        votes_up += 1
    else:
        votes_down += 1

    total = votes_up + votes_down
    # Weighted trust: Bayesian average with prior of 0.5 weight 2
    trust_score = (votes_up + 1) / (total + 2) if total > 0 else 0.5

    conn.execute(
        "UPDATE memories SET votes_up = ?, votes_down = ?, trust_score = ?, "
        "updated_at = datetime('now') WHERE id = ?",
        (votes_up, votes_down, trust_score, memory_id),
    )
    conn.commit()
    conn.close()

    return {
        "id": memory_id,
        "trust_score": round(trust_score, 4),
        "votes_up": votes_up,
        "votes_down": votes_down,
    }


@server.tool(
    description="Return the N most recent memories across all repos."
)
def list_recent(n: int = 20, repo: str | None = None) -> dict:
    """Return the most recent memories."""
    conn = get_db()

    if repo:
        rows = conn.execute(
            "SELECT * FROM memories WHERE repo = ? ORDER BY created_at DESC LIMIT ?",
            (repo, n),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM memories ORDER BY created_at DESC LIMIT ?",
            (n,),
        ).fetchall()

    conn.close()
    results = [_row_to_dict(r) for r in rows]
    return {"results": results, "count": len(results)}


@server.tool(
    description="Return memory counts grouped by repo, plus total count."
)
def get_stats() -> dict:
    """Return aggregate statistics about stored memories."""
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) as cnt FROM memories").fetchone()["cnt"]
    by_repo = conn.execute(
        "SELECT repo, COUNT(*) as cnt FROM memories GROUP BY repo ORDER BY cnt DESC"
    ).fetchall()

    # Additional stats
    avg_trust = conn.execute(
        "SELECT AVG(trust_score) as avg FROM memories"
    ).fetchone()["avg"]

    conn.close()

    return {
        "total_memories": total,
        "by_repo": [{"repo": r["repo"], "count": r["cnt"]} for r in by_repo],
        "avg_trust_score": round(avg_trust or 0.0, 4),
        "db_path": str(DB_PATH),
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Ensure the database and schema exist before the server starts
    get_db().close()
    server.run(transport="stdio")
