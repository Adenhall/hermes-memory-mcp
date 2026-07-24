# Memory MCP Server

A repo-native MCP (Model Context Protocol) server for AI agent memory. Provides
full-text search (SQLite FTS5), entity resolution, and trust scoring, stored in
`.memory/memory.db`. Any MCP-compatible agent can connect via stdio.

## Features

- **add_memory** — Store a fact with entities, tags, and repo context
- **search_memory** — Full-text search across content, entities, and tags (FTS5)
- **probe** — Retrieve all facts linked to a given entity
- **reason** — Find facts connecting multiple entities (intersection)
- **rate_fact** — Up/down vote to adjust trust scores
- **list_recent** — Get the N most recent memories
- **get_stats** — Memory counts per repo and average trust score

## Requirements

- Python 3.10+
- `mcp` package (installed via pip)

## Quick Start

```bash
# Install the MCP SDK
pip install mcp

# Run the server (stdio transport)
python memory_mcp.py
```

The server creates `.memory/memory.db` on first run (schema is auto-applied).

## MCP Client Configuration

Add to your agent's MCP configuration file.

### Hermes

Add to `~/.hermes/mcp.json`:

```json
{
  "mcpServers": {
    "memory": {
      "command": "python",
      "args": ["/absolute/path/to/memory_mcp.py"]
    }
  }
}
```

### Claude Code (VS Code / CLI)

Add to `.mcp.json` in your project root:

```json
{
  "mcpServers": {
    "memory": {
      "type": "stdio",
      "command": "python",
      "args": ["memory_mcp.py"]
    }
  }
}
```

### OpenCode / Kiro

Add to `.opencode.json` or the agent's MCP config:

```json
{
  "mcp": {
    "memory": {
      "command": "python",
      "args": ["memory_mcp.py"]
    }
  }
}
```

### Generic MCP Client (Claude Desktop, etc.)

```json
{
  "mcpServers": {
    "memory": {
      "command": "python",
      "args": ["/absolute/path/to/memory_mcp.py"]
    }
  }
}
```

Use an absolute path if the client launches from a different working directory.

## Tool Reference

### add_memory

```
content: string (required) — The fact or memory text
entities: string[] — Entity names linked to this memory
tags: string[] — Tags for categorization
repo: string — Namespace (default: "default")
```

Returns: `{"id": <int>, "status": "added"}`

### search_memory

```
query: string (required) — FTS5 search query
limit: int — Max results (default: 10)
repo: string — Optional repo filter
```

Returns: `{"results": [...], "count": <int>, "query": "..."}`

### probe

```
entity: string (required) — Entity name to look up
```

Returns: `{"entity": "...", "results": [...], "count": <int>}`

### reason

```
entities: string[] (required) — Entity names to intersect
repo: string — Optional repo filter
```

Returns: `{"entities": [...], "results": [...], "count": <int>}`

### rate_fact

```
memory_id: int (required) — Memory ID to rate
vote: int (required) — 1 (confirm) or -1 (refute)
```

Returns: `{"id": <int>, "trust_score": <float>, "votes_up": <int>, "votes_down": <int>}`

### list_recent

```
n: int — Number of memories (default: 20)
repo: string — Optional repo filter
```

Returns: `{"results": [...], "count": <int>}`

### get_stats

No parameters.

Returns: `{"total_memories": <int>, "by_repo": [...], "avg_trust_score": <float>, "db_path": "..."}`

## Trust Score

Trust scores use a Bayesian average with a prior of 0.5 (weight 2):

```
trust_score = (votes_up + 1) / (votes_up + votes_down + 2)
```

This prevents a single vote from pushing the score to 1.0 or 0.0. New memories
start at 0.5 (neutral).

## Schema

The database schema is in `.memory/schema.sql`. It creates:

- `memories` table — Primary data store
- `memories_fts` — FTS5 virtual table for full-text search
- Triggers to keep FTS index in sync on INSERT/UPDATE/DELETE
- Indexes on entities, tags, repo, and created_at

## Testing

```bash
python test_memory.py
```

All tests create temporary databases — no persistent data is modified.

## Database File

`.memory/memory.db` is a standard SQLite file. It can be committed to git and
used across Windows, macOS, and Linux. Add `.memory/memory.db` to `.gitattributes`
if you want to treat it as binary:

```
.memory/memory.db binary
```

## License

MIT
