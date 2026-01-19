#!/usr/bin/env python3
"""
Claude Code Conversation Logger - Sync Script

Syncs Claude Code JSONL session files to SQLite database.
"""

import json
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Optional, Dict, Any, List


# Configuration
CLAUDE_DIR = Path.home() / ".claude" / "projects"
DB_PATH = Path(__file__).parent / "claude_logs.db"
SCHEMA_PATH = Path(__file__).parent / "schema.sql"
EXPORT_DIR = Path(__file__).parent / "jsonl_exports"


def init_database(db_path: Path) -> sqlite3.Connection:
    """Initialize the database with schema if needed."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # Read and execute schema
    if SCHEMA_PATH.exists():
        with open(SCHEMA_PATH, 'r') as f:
            conn.executescript(f.read())
        conn.commit()

    return conn


def extract_content(message_data: Dict[str, Any]) -> tuple[str, Optional[str]]:
    """Extract text content and thinking from a message."""
    msg = message_data.get("message", {})
    content_raw = msg.get("content", "")
    thinking = None
    content_text = ""

    if isinstance(content_raw, str):
        content_text = content_raw
    elif isinstance(content_raw, list):
        # Assistant messages have content as array
        text_parts = []
        for item in content_raw:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    text_parts.append(item.get("text", ""))
                elif item.get("type") == "thinking":
                    thinking = item.get("thinking", "")
            elif isinstance(item, str):
                text_parts.append(item)
        content_text = "\n".join(text_parts)

    return content_text, thinking


def get_existing_uuids(conn: sqlite3.Connection, session_id: str) -> set:
    """Get all existing message UUIDs for a session."""
    cursor = conn.execute(
        "SELECT uuid FROM messages WHERE session_id = ?",
        (session_id,)
    )
    return {row[0] for row in cursor.fetchall()}


def parse_jsonl_file(filepath: Path) -> List[Dict[str, Any]]:
    """Parse a JSONL file and return list of records."""
    records = []
    with open(filepath, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"  Warning: Failed to parse line {line_num}: {e}")
    return records


def sync_session(conn: sqlite3.Connection, jsonl_path: Path, project_path: str) -> Dict[str, int]:
    """Sync a single session file to the database."""
    stats = {"new_messages": 0, "skipped": 0}

    records = parse_jsonl_file(jsonl_path)
    if not records:
        return stats

    # Extract session_id from filename
    session_id = jsonl_path.stem

    # Get existing UUIDs to skip duplicates
    existing_uuids = get_existing_uuids(conn, session_id)

    # Find first user message for first_prompt and timestamps
    first_prompt = None
    first_timestamp = None
    last_timestamp = None
    version = None
    new_messages = []

    for record in records:
        record_type = record.get("type")

        # Skip non-message types
        if record_type not in ("user", "assistant"):
            continue

        uuid = record.get("uuid")
        if not uuid:
            continue

        # Skip already synced messages
        if uuid in existing_uuids:
            stats["skipped"] += 1
            continue

        timestamp = record.get("timestamp", "")

        # Track timestamps
        if first_timestamp is None or timestamp < first_timestamp:
            first_timestamp = timestamp
        if last_timestamp is None or timestamp > last_timestamp:
            last_timestamp = timestamp

        # Get version from first record that has it
        if version is None:
            version = record.get("version")

        # Extract content
        content, thinking = extract_content(record)

        # Get first user prompt
        if record_type == "user" and first_prompt is None:
            first_prompt = content[:500] if content else None  # Truncate for display

        # Get model for assistant messages
        model = None
        if record_type == "assistant":
            msg = record.get("message", {})
            model = msg.get("model")

        new_messages.append({
            "session_id": session_id,
            "uuid": uuid,
            "parent_uuid": record.get("parentUuid"),
            "role": record.get("message", {}).get("role", record_type),
            "content": content,
            "thinking": thinking,
            "timestamp": timestamp,
            "message_type": record_type,
            "model": model,
        })

    # Insert new messages
    if new_messages:
        conn.executemany("""
            INSERT OR IGNORE INTO messages
            (session_id, uuid, parent_uuid, role, content, thinking, timestamp, message_type, model)
            VALUES (:session_id, :uuid, :parent_uuid, :role, :content, :thinking, :timestamp, :message_type, :model)
        """, new_messages)
        stats["new_messages"] = len(new_messages)

    # Update or insert session record
    if first_timestamp:
        # Check if session exists
        cursor = conn.execute(
            "SELECT session_id FROM sessions WHERE session_id = ?",
            (session_id,)
        )

        if cursor.fetchone():
            # Update existing session
            conn.execute("""
                UPDATE sessions
                SET updated_at = ?,
                    message_count = (SELECT COUNT(*) FROM messages WHERE session_id = ?)
                WHERE session_id = ?
            """, (last_timestamp or first_timestamp, session_id, session_id))
        else:
            # Insert new session
            conn.execute("""
                INSERT INTO sessions (session_id, project_path, created_at, updated_at, first_prompt, version, message_count)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                session_id,
                project_path,
                first_timestamp,
                last_timestamp or first_timestamp,
                first_prompt,
                version,
                len(new_messages)
            ))

    conn.commit()
    return stats


def sync_all_sessions(conn: sqlite3.Connection, verbose: bool = True) -> Dict[str, int]:
    """Sync all session files from Claude directory."""
    total_stats = {"sessions": 0, "new_messages": 0, "skipped": 0}

    if not CLAUDE_DIR.exists():
        print(f"Claude directory not found: {CLAUDE_DIR}")
        return total_stats

    # Find all project directories
    for project_dir in CLAUDE_DIR.iterdir():
        if not project_dir.is_dir():
            continue

        project_path = project_dir.name

        # Find all .jsonl session files
        for jsonl_file in project_dir.glob("*.jsonl"):
            if verbose:
                print(f"Syncing: {jsonl_file.name}")

            try:
                stats = sync_session(conn, jsonl_file, project_path)
                total_stats["sessions"] += 1
                total_stats["new_messages"] += stats["new_messages"]
                total_stats["skipped"] += stats["skipped"]

                if verbose and stats["new_messages"] > 0:
                    print(f"  -> Added {stats['new_messages']} new messages")
            except Exception as e:
                print(f"  Error syncing {jsonl_file.name}: {e}")

    return total_stats


def query_sessions(conn: sqlite3.Connection, limit: int = 10):
    """Display recent sessions."""
    cursor = conn.execute("""
        SELECT session_id, project_path, created_at, message_count,
               substr(first_prompt, 1, 80) as prompt_preview
        FROM sessions
        ORDER BY created_at DESC
        LIMIT ?
    """, (limit,))

    print(f"\n{'='*80}")
    print(f"Recent Sessions (last {limit})")
    print(f"{'='*80}")

    for row in cursor:
        print(f"\nSession: {row['session_id'][:8]}...")
        print(f"  Project: {row['project_path']}")
        print(f"  Created: {row['created_at']}")
        print(f"  Messages: {row['message_count']}")
        if row['prompt_preview']:
            print(f"  First prompt: {row['prompt_preview']}...")


def query_messages(conn: sqlite3.Connection, session_id: str, limit: int = 20):
    """Display messages from a session."""
    # Allow partial session_id match
    cursor = conn.execute("""
        SELECT role, content, timestamp
        FROM messages
        WHERE session_id LIKE ?
        ORDER BY timestamp
        LIMIT ?
    """, (f"{session_id}%", limit))

    messages = cursor.fetchall()
    if not messages:
        print(f"No messages found for session: {session_id}")
        return

    print(f"\n{'='*80}")
    print(f"Messages for session: {session_id}")
    print(f"{'='*80}")

    for msg in messages:
        role_indicator = "[USER]" if msg['role'] == 'user' else "[ASSISTANT]"
        content_preview = msg['content'][:200] + "..." if len(msg['content']) > 200 else msg['content']
        print(f"\n{role_indicator} ({msg['timestamp'][:19]})")
        print(f"  {content_preview}")


def search_content(conn: sqlite3.Connection, keyword: str, limit: int = 10):
    """Search messages by keyword."""
    cursor = conn.execute("""
        SELECT m.session_id, m.role, m.content, m.timestamp,
               s.first_prompt
        FROM messages m
        JOIN sessions s ON m.session_id = s.session_id
        WHERE m.content LIKE ?
        ORDER BY m.timestamp DESC
        LIMIT ?
    """, (f"%{keyword}%", limit))

    results = cursor.fetchall()
    print(f"\n{'='*80}")
    print(f"Search results for: '{keyword}' ({len(results)} matches)")
    print(f"{'='*80}")

    for row in results:
        print(f"\nSession: {row['session_id'][:8]}...")
        print(f"  Role: {row['role']}")
        print(f"  Time: {row['timestamp'][:19]}")
        content_preview = row['content'][:150] + "..." if len(row['content']) > 150 else row['content']
        print(f"  Content: {content_preview}")


def export_jsonl_files(verbose: bool = True) -> Dict[str, int]:
    """Export all JSONL files to the exports directory, organized by project."""
    stats = {"projects": 0, "files_copied": 0, "files_skipped": 0}

    if not CLAUDE_DIR.exists():
        print(f"Claude directory not found: {CLAUDE_DIR}")
        return stats

    # Create export directory
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    # Find all project directories
    for project_dir in CLAUDE_DIR.iterdir():
        if not project_dir.is_dir():
            continue

        project_name = project_dir.name
        # Convert project path to readable format (e.g., -srv-home-shiqiu -> srv/home/shiqiu)
        readable_name = project_name.lstrip('-').replace('-', '/')

        # Create project subdirectory in exports
        export_project_dir = EXPORT_DIR / project_name
        export_project_dir.mkdir(parents=True, exist_ok=True)

        project_has_files = False

        # Copy all .jsonl files
        for jsonl_file in project_dir.glob("*.jsonl"):
            dest_file = export_project_dir / jsonl_file.name

            # Check if file needs to be copied (new or modified)
            if dest_file.exists():
                src_mtime = jsonl_file.stat().st_mtime
                dest_mtime = dest_file.stat().st_mtime
                src_size = jsonl_file.stat().st_size
                dest_size = dest_file.stat().st_size

                # Skip if destination is up to date
                if dest_mtime >= src_mtime and dest_size == src_size:
                    stats["files_skipped"] += 1
                    continue

            # Copy the file
            shutil.copy2(jsonl_file, dest_file)
            stats["files_copied"] += 1
            project_has_files = True

            if verbose:
                print(f"  Exported: {project_name}/{jsonl_file.name}")

        if project_has_files:
            stats["projects"] += 1
            if verbose:
                print(f"Project: {readable_name}")

    return stats


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Claude Code Conversation Logger - Sync JSONL sessions to SQLite"
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="sync",
        choices=["sync", "export", "sessions", "messages", "search", "stats"],
        help="Command to run (default: sync)"
    )
    parser.add_argument(
        "--session", "-s",
        help="Session ID (for 'messages' command)"
    )
    parser.add_argument(
        "--query", "-q",
        help="Search query (for 'search' command)"
    )
    parser.add_argument(
        "--limit", "-l",
        type=int,
        default=10,
        help="Limit results (default: 10)"
    )
    parser.add_argument(
        "--quiet", "-Q",
        action="store_true",
        help="Quiet mode (less output)"
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DB_PATH,
        help=f"Database path (default: {DB_PATH})"
    )

    args = parser.parse_args()

    # Initialize database
    conn = init_database(args.db)

    try:
        if args.command == "sync":
            print(f"Syncing Claude Code sessions to: {args.db}")
            print(f"Scanning: {CLAUDE_DIR}")
            stats = sync_all_sessions(conn, verbose=not args.quiet)
            print(f"\nSync complete!")
            print(f"  Sessions processed: {stats['sessions']}")
            print(f"  New messages added: {stats['new_messages']}")
            print(f"  Messages skipped (already synced): {stats['skipped']}")

            # Also export JSONL files
            print(f"\nExporting JSONL files to: {EXPORT_DIR}")
            export_stats = export_jsonl_files(verbose=not args.quiet)
            print(f"Export complete!")
            print(f"  Files copied: {export_stats['files_copied']}")
            print(f"  Files skipped (up to date): {export_stats['files_skipped']}")

        elif args.command == "export":
            print(f"Exporting JSONL files to: {EXPORT_DIR}")
            print(f"Source: {CLAUDE_DIR}")
            export_stats = export_jsonl_files(verbose=not args.quiet)
            print(f"\nExport complete!")
            print(f"  Projects with updates: {export_stats['projects']}")
            print(f"  Files copied: {export_stats['files_copied']}")
            print(f"  Files skipped (up to date): {export_stats['files_skipped']}")

        elif args.command == "sessions":
            query_sessions(conn, args.limit)

        elif args.command == "messages":
            if not args.session:
                print("Error: --session/-s required for 'messages' command")
                sys.exit(1)
            query_messages(conn, args.session, args.limit)

        elif args.command == "search":
            if not args.query:
                print("Error: --query/-q required for 'search' command")
                sys.exit(1)
            search_content(conn, args.query, args.limit)

        elif args.command == "stats":
            cursor = conn.execute("SELECT COUNT(*) FROM sessions")
            session_count = cursor.fetchone()[0]
            cursor = conn.execute("SELECT COUNT(*) FROM messages")
            message_count = cursor.fetchone()[0]
            cursor = conn.execute("SELECT COUNT(DISTINCT project_path) FROM sessions")
            project_count = cursor.fetchone()[0]

            print(f"\nDatabase Statistics")
            print(f"  Database: {args.db}")
            print(f"  Total sessions: {session_count}")
            print(f"  Total messages: {message_count}")
            print(f"  Unique projects: {project_count}")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
