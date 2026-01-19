# Claude Logger

Sync Claude Code conversations to SQLite + export JSONL files.

## Usage

```bash
# Sync (SQLite + JSONL export)
python3 ~/claude-logger/claude_log_sync.py sync

# Query sessions
python3 ~/claude-logger/claude_log_sync.py sessions

# Search content
python3 ~/claude-logger/claude_log_sync.py search -q "keyword"

# View session messages
python3 ~/claude-logger/claude_log_sync.py messages -s <session_id>
```

## Database Queries

```bash
# Recent sessions
sqlite3 ~/claude-logger/claude_logs.db "SELECT session_id, first_prompt, created_at FROM sessions ORDER BY created_at DESC LIMIT 10;"

# Messages in a session
sqlite3 ~/claude-logger/claude_logs.db "SELECT role, substr(content,1,100) FROM messages WHERE session_id LIKE 'xxx%' ORDER BY timestamp;"

# Search by keyword
sqlite3 ~/claude-logger/claude_logs.db "SELECT session_id, content FROM messages WHERE content LIKE '%keyword%' LIMIT 10;"

# Sessions by date
sqlite3 ~/claude-logger/claude_logs.db "SELECT * FROM sessions WHERE created_at >= '2026-01-19' ORDER BY created_at;"
```

## Output

- `claude_logs.db` - SQLite database
- `jsonl_exports/` - JSONL files organized by project
