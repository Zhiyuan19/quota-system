# -*- coding: utf-8 -*-
"""SQLite 持久层（标准库 sqlite3，无额外 ORM 依赖）。"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    site TEXT,
    description TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    ext TEXT NOT NULL,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'uploaded',
    error TEXT,
    created_at TEXT NOT NULL,
    parsed_at TEXT,
    parse_meta TEXT
);
CREATE INDEX IF NOT EXISTS idx_files_project ON files(project_id);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    locator TEXT NOT NULL,
    block_type TEXT NOT NULL,
    text TEXT NOT NULL,
    meta TEXT
);
CREATE INDEX IF NOT EXISTS idx_documents_file ON documents(file_id);
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    evidence TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.5,
    status TEXT NOT NULL DEFAULT 'extracted',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_facts_project ON facts(project_id);
CREATE INDEX IF NOT EXISTS idx_facts_file ON facts(file_id);
CREATE TABLE IF NOT EXISTS change_sets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    name TEXT NOT NULL,
    summary TEXT,
    ops_json TEXT NOT NULL,
    base_file_id TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    applied_at TEXT,
    output_path TEXT,
    output_name TEXT,
    write_report TEXT,
    include_baseline INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_changesets_project ON change_sets(project_id);
CREATE TABLE IF NOT EXISTS cell_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    changeset_id TEXT NOT NULL,
    sheet TEXT NOT NULL,
    coord TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    old_formula TEXT,
    new_formula TEXT,
    old_is_array INTEGER NOT NULL DEFAULT 0,
    new_is_array INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    editor TEXT DEFAULT 'user',
    revision_file TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cell_edits_cs ON cell_edits(changeset_id);
CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    title TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_project ON chat_sessions(project_id);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id);
CREATE TABLE IF NOT EXISTS rule_overrides (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    ops_json TEXT NOT NULL,
    reply TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    source TEXT NOT NULL DEFAULT 'model',
    created_at TEXT NOT NULL,
    confirmed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_rule_overrides_project ON rule_overrides(project_id);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class Database:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "design_agent.db"
        self._init()

    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init(self):
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            # 轻量迁移：老库补列（CREATE TABLE IF NOT EXISTS 不会补列）
            self._ensure_column(conn, "change_sets", "include_baseline", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "change_sets", "updated_at", "TEXT")
            for col, ddl in (("old_is_array", "INTEGER NOT NULL DEFAULT 0"),
                             ("new_is_array", "INTEGER NOT NULL DEFAULT 0")):
                self._ensure_column(conn, "cell_edits", col, ddl)

    @staticmethod
    def _ensure_column(conn, table: str, column: str, ddl: str):
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    @contextmanager
    def session(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def row_to_dict(row):
        if row is None:
            return None
        d = dict(row)
        for key in ("parse_meta", "meta"):
            if key in d and isinstance(d[key], str):
                try:
                    d[key] = json.loads(d[key])
                except Exception:
                    pass
        return d
