import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from config import settings


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path or settings.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | None = None) -> None:
    """Initialize SQLite schema and seed sample fields if empty."""
    with db_session(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS fields (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                size_acres REAL NOT NULL,
                crop_type TEXT DEFAULT 'Mixed Crops',
                location TEXT DEFAULT 'Village Sector A',
                created_at TEXT NOT NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_code TEXT NOT NULL UNIQUE,
                field_id INTEGER,
                field_name TEXT NOT NULL,
                field_size_acres REAL NOT NULL,
                scheduled_date TEXT NOT NULL,
                scheduled_time TEXT DEFAULT 'Morning (09:00 AM)',
                status TEXT NOT NULL,
                notes TEXT DEFAULT '',
                is_simulated INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (field_id) REFERENCES fields(id) ON DELETE SET NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversation_sessions (
                session_id TEXT PRIMARY KEY,
                pending_intent TEXT,
                selected_field_id INTEGER,
                selected_field_name TEXT,
                selected_field_size REAL,
                scheduled_date TEXT,
                scheduled_time TEXT,
                awaiting_confirmation INTEGER NOT NULL DEFAULT 0,
                last_question_slot TEXT,
                history_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL
            )
            """
        )

        count = conn.execute("SELECT COUNT(*) FROM fields").fetchone()[0]
        if count == 0:
            now = _utc_now_iso()
            conn.executemany(
                """
                INSERT INTO fields (name, size_acres, crop_type, location, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    ("My First Field", 2.0, "Wheat", "North Plot", now),
                    ("Vegetable Farm", 1.0, "Vegetables", "East Plot", now),
                ],
            )
