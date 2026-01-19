-- Claude Code Conversation Logger Schema
-- Database: SQLite

-- Sessions table: stores metadata for each conversation session
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    project_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    first_prompt TEXT,
    version TEXT,
    message_count INTEGER DEFAULT 0
);

-- Messages table: stores individual messages in each session
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    uuid TEXT UNIQUE NOT NULL,
    parent_uuid TEXT,
    role TEXT NOT NULL,  -- 'user' or 'assistant'
    content TEXT NOT NULL,
    thinking TEXT,  -- Claude's thinking process (if available)
    timestamp TEXT NOT NULL,
    message_type TEXT,  -- 'user', 'assistant', 'summary', etc.
    model TEXT,  -- model used for assistant messages
    FOREIGN KEY (session_id) REFERENCES sessions(session_id)
);

-- Indexes for faster queries
CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id);
CREATE INDEX IF NOT EXISTS idx_messages_timestamp ON messages(timestamp);
CREATE INDEX IF NOT EXISTS idx_messages_role ON messages(role);
CREATE INDEX IF NOT EXISTS idx_sessions_project_path ON sessions(project_path);
CREATE INDEX IF NOT EXISTS idx_sessions_created_at ON sessions(created_at);

-- Full-text search index for content (optional, enables LIKE queries to be faster)
-- Note: For advanced FTS, consider using FTS5 extension
