## Summary

Implements a repo-native MCP server for AI agent memory stored in `.memory/memory.db`. Provides full-text search (SQLite FTS5), entity resolution, and Bayesian trust scoring.

## Files Changed

- `.memory/schema.sql` — SQLite schema (memories table + FTS5 virtual table + triggers)
- `memory_mcp.py` — MCP server over stdio with 7 tools
- `test_memory.py` — 51 end-to-end tests covering all operations
- `README.md` — Setup and configuration for Hermes, Claude Code, OpenCode, Kiro
- `.gitignore` — Python exclusions

## Tools Exposed

| Tool | Description |
|------|-------------|
| add_memory | Insert a fact with entities, tags, repo |
| search_memory | FTS5 full-text search across content/entities/tags |
| probe | All facts linked to an entity |
| reason | Facts connecting multiple entities (intersection) |
| rate_fact | Up/down vote with Bayesian trust scoring |
| list_recent | N most recent memories |
| get_stats | Memory counts per repo + avg trust |

## Verification

```
$ python test_memory.py
RESULTS: 51 passed, 0 failed out of 51 checks
ALL TESTS PASSED
```

- Schema auto-applied on first run
- FTS5 triggers keep index in sync on INSERT/UPDATE/DELETE
- SQLite WAL mode for concurrent access
- Zero external dependencies beyond `mcp` SDK + Python stdlib
- Database portable across Windows, macOS, Linux

## CI

No CI configured yet — repo is a new standalone project. Tests run locally: `python test_memory.py`.

Closes #1
