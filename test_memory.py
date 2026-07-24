#!/usr/bin/env python3
"""
End-to-end tests for Memory MCP Server.

Tests all database operations directly, validating the schema, CRUD, FTS5 search,
entity resolution, trust scoring, and statistics.

Usage:
    python test_memory.py

All tests use a temporary database that is cleaned up after the run.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Test setup
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent
SCHEMA_PATH = REPO_ROOT / ".memory" / "schema.sql"

# Ensure schema exists before tests
assert SCHEMA_PATH.exists(), f"Schema not found at {SCHEMA_PATH}"


def fresh_db():
    """Create a temporary database with the schema applied."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    conn = sqlite3.connect(tmp.name)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    schema_sql = SCHEMA_PATH.read_text()
    conn.executescript(schema_sql)
    conn.commit()
    return conn, tmp.name


def row_to_dict(row: sqlite3.Row) -> dict:
    """Convert row to dict with parsed JSON fields."""
    d = dict(row)
    for field in ("entities", "tags"):
        try:
            d[field] = json.loads(d[field])
        except (json.JSONDecodeError, TypeError):
            d[field] = []
    return d


def add_memory(conn, content, entities=None, tags=None, repo="default"):
    """Helper: insert a memory and return the row."""
    entities_json = json.dumps(entities or [])
    tags_json = json.dumps(tags or [])
    cur = conn.execute(
        "INSERT INTO memories (content, entities, tags, repo) VALUES (?, ?, ?, ?)",
        (content, entities_json, tags_json, repo),
    )
    conn.commit()
    mem_id = cur.lastrowid
    return conn.execute("SELECT * FROM memories WHERE id = ?", (mem_id,)).fetchone()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

passed = 0
failed = 0


def check(condition, msg):
    global passed, failed
    if condition:
        passed += 1
        print(f"  PASS: {msg}")
    else:
        failed += 1
        print(f"  FAIL: {msg}")


# --- Test 1: Schema application ---

print("Test 1: Schema application")
conn, db_path = fresh_db()
try:
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%' ORDER BY name"
    ).fetchall()
    table_names = [t[0] for t in tables]
    check("memories" in table_names, "memories table exists")
    check(any("fts" in t for t in table_names), "FTS5 virtual tables exist")

    triggers = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' ORDER BY name"
    ).fetchall()
    trigger_names = [t[0] for t in triggers]
    check("memories_ai" in trigger_names, "INSERT trigger exists")
    check("memories_ad" in trigger_names, "DELETE trigger exists")
    check("memories_au" in trigger_names, "UPDATE trigger exists")

    indexes = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' ORDER BY name"
    ).fetchall()
    index_names = [i[0] for i in indexes]
    check("idx_memories_entities" in index_names, "entities index exists")
    check("idx_memories_repo" in index_names, "repo index exists")
    check("idx_memories_created" in index_names, "created_at index exists")
finally:
    conn.close()
    os.unlink(db_path)


# --- Test 2: add_memory ---

print("\nTest 2: add_memory")
conn, db_path = fresh_db()
try:
    row = add_memory(conn, "Python is a great programming language",
                     entities=["Python", "Programming"], tags=["language", "fact"])
    d = row_to_dict(row)
    check(d["content"] == "Python is a great programming language", "content stored correctly")
    check(d["entities"] == ["Python", "Programming"], "entities stored correctly")
    check(d["tags"] == ["language", "fact"], "tags stored correctly")
    check(d["repo"] == "default", "default repo is 'default'")
    check(d["trust_score"] == 0.5, "default trust_score is 0.5")
    check(d["votes_up"] == 0, "default votes_up is 0")
    check(d["votes_down"] == 0, "default votes_down is 0")
    check(d["id"] == 1, "first ID is 1")

    # Test with custom repo
    row2 = add_memory(conn, "SQLite supports FTS5", entities=["SQLite"], repo="myproject")
    check(row_to_dict(row2)["repo"] == "myproject", "custom repo stored correctly")

    # Test with empty entities/tags
    row3 = add_memory(conn, "Just a plain fact")
    check(row_to_dict(row3)["entities"] == [], "empty entities default to []")
    check(row_to_dict(row3)["tags"] == [], "empty tags default to []")
finally:
    conn.close()
    os.unlink(db_path)


# --- Test 3: search_memory (FTS5) ---

print("\nTest 3: search_memory")
conn, db_path = fresh_db()
try:
    add_memory(conn, "Python is used for data science",
               entities=["Python", "Data Science"], tags=["programming"])
    add_memory(conn, "SQLite is a lightweight database",
               entities=["SQLite", "Database"], tags=["storage"])
    add_memory(conn, "Python and SQLite work well together",
               entities=["Python", "SQLite"], tags=["integration"])

    # Search by content
    rows = conn.execute(
        "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
        "WHERE memories_fts MATCH ? ORDER BY rank LIMIT 10",
        ("Python",),
    ).fetchall()
    check(len(rows) >= 2, f"FTS search for 'Python' returns >= 2 results (got {len(rows)})")

    # Search by entity
    rows = conn.execute(
        "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
        "WHERE memories_fts MATCH ? ORDER BY rank LIMIT 10",
        ("SQLite",),
    ).fetchall()
    check(len(rows) >= 2, f"FTS search for 'SQLite' returns >= 2 results (got {len(rows)})")

    # Search with no match
    rows = conn.execute(
        "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
        "WHERE memories_fts MATCH ? ORDER BY rank LIMIT 10",
        ("zzz_nonexistent_zzz",),
    ).fetchall()
    check(len(rows) == 0, "FTS search for nonexistent term returns 0 results")

    # Search with repo filter
    rows = conn.execute(
        "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
        "WHERE memories_fts MATCH ? AND m.repo = ? ORDER BY rank LIMIT 10",
        ("Python", "default"),
    ).fetchall()
    check(len(rows) >= 2, "FTS search with repo filter works")
finally:
    conn.close()
    os.unlink(db_path)


# --- Test 4: probe (entity lookup) ---

print("\nTest 4: probe")
conn, db_path = fresh_db()
try:
    add_memory(conn, "Alice works at Acme Corp", entities=["Alice", "Acme Corp"])
    add_memory(conn, "Alice is a software engineer", entities=["Alice", "Engineering"])
    add_memory(conn, "Bob works at Globex", entities=["Bob", "Globex"])

    rows = conn.execute(
        "SELECT * FROM memories WHERE entities LIKE ? ORDER BY created_at DESC",
        ("%Alice%",),
    ).fetchall()
    check(len(rows) == 2, f"probe 'Alice' returns 2 results (got {len(rows)})")

    rows = conn.execute(
        "SELECT * FROM memories WHERE entities LIKE ? ORDER BY created_at DESC",
        ("%Bob%",),
    ).fetchall()
    check(len(rows) == 1, f"probe 'Bob' returns 1 result (got {len(rows)})")

    rows = conn.execute(
        "SELECT * FROM memories WHERE entities LIKE ? ORDER BY created_at DESC",
        ("%Charlie%",),
    ).fetchall()
    check(len(rows) == 0, "probe 'Charlie' returns 0 results")
finally:
    conn.close()
    os.unlink(db_path)


# --- Test 5: reason (multi-entity intersection) ---

print("\nTest 5: reason")
conn, db_path = fresh_db()
try:
    add_memory(conn, "Alice and Bob worked on Project X together",
               entities=["Alice", "Bob", "Project X"])
    add_memory(conn, "Alice presented at PyCon", entities=["Alice", "PyCon"])
    add_memory(conn, "Bob reviewed the design doc", entities=["Bob", "Design"])

    # Intersection: Alice AND Bob
    rows = conn.execute(
        "SELECT * FROM memories WHERE entities LIKE ? AND entities LIKE ?",
        ("%Alice%", "%Bob%"),
    ).fetchall()
    check(len(rows) == 1, f"reason(Alice, Bob) returns 1 result (got {len(rows)})")
    d = row_to_dict(rows[0])
    check("Project X" in d.get("entities", []), "result contains Project X")

    # Intersection: Alice AND PyCon
    rows = conn.execute(
        "SELECT * FROM memories WHERE entities LIKE ? AND entities LIKE ?",
        ("%Alice%", "%PyCon%"),
    ).fetchall()
    check(len(rows) == 1, "reason(Alice, PyCon) returns 1 result")

    # Intersection: Alice AND Charlie (no match)
    rows = conn.execute(
        "SELECT * FROM memories WHERE entities LIKE ? AND entities LIKE ?",
        ("%Alice%", "%Charlie%"),
    ).fetchall()
    check(len(rows) == 0, "reason(Alice, Charlie) returns 0 results")

    # Three-entity intersection
    rows = conn.execute(
        "SELECT * FROM memories WHERE entities LIKE ? AND entities LIKE ? AND entities LIKE ?",
        ("%Alice%", "%Bob%", "%Project X%"),
    ).fetchall()
    check(len(rows) == 1, "reason(Alice, Bob, Project X) returns 1 result")
finally:
    conn.close()
    os.unlink(db_path)


# --- Test 6: rate_fact ---

print("\nTest 6: rate_fact")
conn, db_path = fresh_db()
try:
    add_memory(conn, "The sky is blue", entities=["Sky"], tags=["fact"])

    # Upvote — two-step: increment count then compute trust
    conn.execute(
        "UPDATE memories SET votes_up = votes_up + 1, updated_at = datetime('now') WHERE id = 1"
    )
    conn.commit()
    row = conn.execute("SELECT * FROM memories WHERE id = 1").fetchone()
    conn.execute(
        "UPDATE memories SET trust_score = (votes_up + 1.0) / (votes_up + votes_down + 2.0) WHERE id = 1"
    )
    conn.commit()
    row = conn.execute("SELECT * FROM memories WHERE id = 1").fetchone()
    check(row["votes_up"] == 1, "votes_up incremented to 1")
    check(abs(row["trust_score"] - 2/3) < 0.001, f"trust_score is ~0.667 (got {row['trust_score']})")

    # Second upvote
    conn.execute(
        "UPDATE memories SET votes_up = votes_up + 1, updated_at = datetime('now') WHERE id = 1"
    )
    conn.commit()
    conn.execute(
        "UPDATE memories SET trust_score = (votes_up + 1.0) / (votes_up + votes_down + 2.0) WHERE id = 1"
    )
    conn.commit()
    row = conn.execute("SELECT * FROM memories WHERE id = 1").fetchone()
    check(row["votes_up"] == 2, "votes_up incremented to 2")
    check(abs(row["trust_score"] - 3/4) < 0.001, f"trust_score is ~0.75 (got {row['trust_score']})")

    # Downvote
    conn.execute(
        "UPDATE memories SET votes_down = votes_down + 1, updated_at = datetime('now') WHERE id = 1"
    )
    conn.commit()
    conn.execute(
        "UPDATE memories SET trust_score = (votes_up + 1.0) / (votes_up + votes_down + 2.0) WHERE id = 1"
    )
    conn.commit()
    row = conn.execute("SELECT * FROM memories WHERE id = 1").fetchone()
    check(row["votes_down"] == 1, "votes_down incremented to 1")
    check(abs(row["trust_score"] - 3/5) < 0.001, f"trust_score is ~0.6 (got {row['trust_score']})")

    # Rate nonexistent memory
    row = conn.execute("SELECT * FROM memories WHERE id = 999").fetchone()
    check(row is None, "nonexistent memory returns None")
finally:
    conn.close()
    os.unlink(db_path)


# --- Test 7: list_recent ---

print("\nTest 7: list_recent")
conn, db_path = fresh_db()
try:
    for i in range(5):
        add_memory(conn, f"Memory {i+1}", entities=[f"Entity{i+1}"], repo="default")

    rows = conn.execute(
        "SELECT * FROM memories ORDER BY created_at DESC LIMIT 3"
    ).fetchall()
    check(len(rows) == 3, "list_recent(3) returns 3 results")
    # Most recent first
    check(row_to_dict(rows[0])["content"] == "Memory 5", "most recent is Memory 5")

    rows = conn.execute(
        "SELECT * FROM memories ORDER BY created_at DESC LIMIT 10"
    ).fetchall()
    check(len(rows) == 5, "list_recent(10) returns all 5 when only 5 exist")

    # With repo filter
    add_memory(conn, "Other repo memory", repo="other")
    rows = conn.execute(
        "SELECT * FROM memories WHERE repo = 'other' ORDER BY created_at DESC"
    ).fetchall()
    check(len(rows) == 1, "repo filter works in list_recent")
finally:
    conn.close()
    os.unlink(db_path)


# --- Test 8: get_stats ---

print("\nTest 8: get_stats")
conn, db_path = fresh_db()
try:
    add_memory(conn, "Memory A", repo="repo_a")
    add_memory(conn, "Memory B", repo="repo_a")
    add_memory(conn, "Memory C", repo="repo_b")

    total = conn.execute("SELECT COUNT(*) as cnt FROM memories").fetchone()["cnt"]
    check(total == 3, f"total count is 3 (got {total})")

    by_repo = conn.execute(
        "SELECT repo, COUNT(*) as cnt FROM memories GROUP BY repo ORDER BY cnt DESC"
    ).fetchall()
    repo_counts = {r["repo"]: r["cnt"] for r in by_repo}
    check(repo_counts.get("repo_a") == 2, f"repo_a has 2 (got {repo_counts})")
    check(repo_counts.get("repo_b") == 1, f"repo_b has 1 (got {repo_counts})")

    avg_trust = conn.execute(
        "SELECT AVG(trust_score) as avg FROM memories"
    ).fetchone()["avg"]
    check(avg_trust == 0.5, f"average trust_score is 0.5 (got {avg_trust})")

    # Empty stats
    conn2, db_path2 = fresh_db()
    try:
        total2 = conn2.execute("SELECT COUNT(*) as cnt FROM memories").fetchone()["cnt"]
        check(total2 == 0, "empty db has count 0")
    finally:
        conn2.close()
        os.unlink(db_path2)
finally:
    conn.close()
    os.unlink(db_path)


# --- Test 9: Database portability ---

print("\nTest 9: Database portability")
conn, db_path = fresh_db()
try:
    add_memory(conn, "Crossplatform test", entities=["Platform"], tags=["portability"])
    conn.close()

    # Reopen and verify data persists
    conn2 = sqlite3.connect(db_path)
    conn2.row_factory = sqlite3.Row
    rows = conn2.execute("SELECT * FROM memories").fetchall()
    check(len(rows) == 1, "data persists across connection reopen")
    d = row_to_dict(rows[0])
    check(d["content"] == "Crossplatform test", "content preserved")
    check(d["entities"] == ["Platform"], "entities preserved")

    # Verify FTS5 sync survives reopen
    rows = conn2.execute(
        "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
        "WHERE memories_fts MATCH ?", ("Crossplatform",)
    ).fetchall()
    check(len(rows) == 1, "FTS5 index survives reopen")
    conn2.close()
finally:
    os.unlink(db_path)


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

print(f"\n{'='*50}")
print(f"RESULTS: {passed} passed, {failed} failed out of {passed + failed} checks")

if failed > 0:
    print("SOME TESTS FAILED")
    sys.exit(1)
else:
    print("ALL TESTS PASSED")
    sys.exit(0)
