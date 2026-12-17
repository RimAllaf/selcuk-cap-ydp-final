"""Veritabanı katmanı: Yerelde SQLite, canlıda (DATABASE_URL ile) PostgreSQL."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SQLITE_PATH = DATA_DIR / "cap_ydp.sqlite3"
IS_RENDER = bool(os.getenv("RENDER", "").strip())


def ensure_database_config() -> None:
    """Render ortamında kalıcı olmayan SQLite kullanımını engeller."""
    if IS_RENDER and not DATABASE_URL:
        raise RuntimeError(
            "Render ortamında DATABASE_URL tanımlı olmalıdır; aksi halde veriler yeniden başlatmada silinir."
        )


class Database:
    """SQLite ve PostgreSQL (psycopg v3) için ortak bağlam yöneticisi."""

    def __init__(self, db_path: Path | None = None, database_url: str | None = None):
        self.database_url = DATABASE_URL if database_url is None else database_url
        self.db_path = SQLITE_PATH if db_path is None else db_path
        self.is_pg = bool(self.database_url)
        self.conn: Any = None

    def __enter__(self) -> "Database":
        if self.is_pg:
            import psycopg
            from psycopg.rows import dict_row

            self.conn = psycopg.connect(
                self.database_url,
                connect_timeout=15,
                row_factory=dict_row,
            )
        else:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(self.db_path, timeout=15)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        try:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
        finally:
            self.conn.close()

    def _prepare(self, sql: str) -> str:
        if self.is_pg:
            return sql.replace("?", "%s")
        return sql

    def execute(self, sql: str, params: tuple | list = ()) -> Any:
        return self.conn.execute(self._prepare(sql), tuple(params))

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        prepared = self._prepare(sql)
        if self.is_pg:
            with self.conn.cursor() as cur:
                cur.executemany(prepared, rows)
        else:
            self.conn.executemany(prepared, rows)

    def fetchone(self, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
        row = self.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def fetchall(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        rows = self.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def insert_returning_id(self, sql: str, params: tuple | list = ()) -> int:
        if self.is_pg:
            row = self.execute(sql + " RETURNING id", params).fetchone()
            return int(row["id"])
        cur = self.execute(sql, params)
        return int(cur.lastrowid)


def get_db(db_path: Path | None = None, database_url: str | None = None) -> Database:
    return Database(db_path=db_path, database_url=database_url)


def init_schema(db: Database) -> None:
    """İlişkisel veritabanı tablolarını oluşturur (SQLite + PostgreSQL uyumlu)."""
    pk = "SERIAL PRIMARY KEY" if db.is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    blob = "BYTEA" if db.is_pg else "BLOB"

    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id {pk},
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL DEFAULT '',
            student_id TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            csrf_token TEXT NOT NULL,
            expires_at REAL NOT NULL,
            ip_address TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS curriculum_versions (
            id {pk},
            department TEXT NOT NULL,
            version_label TEXT NOT NULL,
            senate_ref TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS catalog_courses (
            id {pk},
            curriculum_version_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            name TEXT NOT NULL,
            semester INTEGER NOT NULL,
            course_type TEXT NOT NULL,
            theory REAL NOT NULL DEFAULT 3,
            lab REAL NOT NULL DEFAULT 0,
            credit REAL NOT NULL DEFAULT 3,
            ects INTEGER NOT NULL DEFAULT 4,
            is_active INTEGER NOT NULL DEFAULT 1,
            updated_by TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (curriculum_version_id) REFERENCES curriculum_versions(id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS protocol_items (
            id {pk},
            protocol_code TEXT NOT NULL,
            source_dept TEXT NOT NULL,
            target_dept TEXT NOT NULL,
            program_type TEXT NOT NULL,
            slot_code TEXT NOT NULL,
            course_code TEXT,
            title TEXT NOT NULL,
            semester INTEGER NOT NULL,
            ects INTEGER NOT NULL,
            is_elective_slot INTEGER NOT NULL DEFAULT 0,
            footnote_no INTEGER,
            exemption_source_code TEXT,
            exemption_source_name TEXT,
            exemption_target_code TEXT,
            exemption_note TEXT,
            sort_order INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS students (
            student_id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL DEFAULT '',
            phone TEXT NOT NULL DEFAULT '',
            program_type TEXT NOT NULL,
            major_faculty TEXT NOT NULL DEFAULT 'Teknoloji Fakültesi',
            major_dept TEXT NOT NULL,
            target_faculty TEXT NOT NULL DEFAULT 'Teknoloji Fakültesi',
            target_dept TEXT NOT NULL DEFAULT 'Bilgisayar Mühendisliği',
            protocol_code TEXT NOT NULL,
            curriculum_version_id INTEGER NOT NULL,
            admission_term TEXT NOT NULL,
            major_gano REAL NOT NULL DEFAULT 0.0,
            major_gano_drop_count INTEGER NOT NULL DEFAULT 0,
            consecutive_no_course_terms INTEGER NOT NULL DEFAULT 0,
            consecutive_low_minor_gano_terms INTEGER NOT NULL DEFAULT 0,
            major_graduated INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'AKTIF',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (curriculum_version_id) REFERENCES curriculum_versions(id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS rule_versions (
            id {pk},
            program_type TEXT NOT NULL,
            version_no INTEGER NOT NULL,
            title TEXT NOT NULL,
            effective_date TEXT NOT NULL,
            senate_ref TEXT NOT NULL,
            article_ref TEXT NOT NULL,
            rules_json TEXT NOT NULL,
            change_reason TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS rule_checks (
            id {pk},
            student_id TEXT NOT NULL,
            term TEXT NOT NULL,
            rule_version_id INTEGER NOT NULL,
            rule_version_snapshot_json TEXT NOT NULL,
            major_gano REAL NOT NULL,
            program_gano REAL NOT NULL,
            completed_ects INTEGER NOT NULL,
            completed_courses INTEGER NOT NULL,
            required_ects INTEGER NOT NULL,
            consecutive_no_course_terms INTEGER NOT NULL DEFAULT 0,
            major_gano_drop_count INTEGER NOT NULL DEFAULT 0,
            warnings_json TEXT NOT NULL,
            overall_status TEXT NOT NULL,
            checked_by TEXT NOT NULL,
            checked_at TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(student_id),
            FOREIGN KEY (rule_version_id) REFERENCES rule_versions(id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS document_requests (
            id {pk},
            student_id TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            due_date TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'ACIK',
            requested_by TEXT NOT NULL,
            fulfilled_doc_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(student_id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS documents (
            id {pk},
            doc_group_id TEXT NOT NULL,
            version_no INTEGER NOT NULL DEFAULT 1,
            is_latest INTEGER NOT NULL DEFAULT 1,
            student_id TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            term TEXT NOT NULL DEFAULT '',
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL UNIQUE,
            mime_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            content {blob} NOT NULL,
            status TEXT NOT NULL DEFAULT 'ONAY_BEKLIYOR',
            review_note TEXT NOT NULL DEFAULT '',
            request_id INTEGER,
            uploaded_by TEXT NOT NULL,
            reviewed_by TEXT,
            reviewed_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(student_id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS student_course_attempts (
            id {pk},
            student_id TEXT NOT NULL,
            protocol_item_id INTEGER,
            slot_code TEXT NOT NULL DEFAULT '',
            course_code TEXT NOT NULL,
            course_name TEXT NOT NULL,
            ects INTEGER NOT NULL,
            term TEXT NOT NULL,
            attempt_no INTEGER NOT NULL DEFAULT 1,
            letter_grade TEXT NOT NULL DEFAULT '-',
            grade_point REAL,
            is_exemption INTEGER NOT NULL DEFAULT 0,
            exemption_footnote INTEGER,
            status TEXT NOT NULL DEFAULT 'ONAY_BEKLIYOR',
            transcript_doc_id INTEGER,
            reason TEXT NOT NULL DEFAULT '',
            submitted_by TEXT NOT NULL,
            reviewed_by TEXT,
            reviewed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(student_id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS messages (
            id {pk},
            student_id TEXT NOT NULL,
            sender_id TEXT NOT NULL,
            sender_name TEXT NOT NULL,
            sender_role TEXT NOT NULL,
            body TEXT NOT NULL,
            attachment_doc_id INTEGER,
            is_read_by_student INTEGER NOT NULL DEFAULT 0,
            is_read_by_coordinator INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(student_id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS decisions (
            id {pk},
            student_id TEXT NOT NULL,
            decision_type TEXT NOT NULL,
            decision_no TEXT NOT NULL,
            decision_date TEXT NOT NULL,
            rule_check_id INTEGER,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ONAYLANDI',
            decided_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(student_id)
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id {pk},
            created_at TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            actor_name TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            student_id TEXT,
            old_value_json TEXT,
            new_value_json TEXT,
            reason TEXT NOT NULL DEFAULT '',
            ip_address TEXT NOT NULL DEFAULT ''
        )
        """,
    ]

    for stmt in statements:
        db.execute(stmt)
