import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from modules.natural_disaster import NaturalDisaster

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "instance", "disasters.db")

COLUMNS = ("source", "external_id", "type", "title", "lat", "lon", "date",
           "magnitude", "magnitude_label", "severity", "deaths", "url")


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    with closing(connect(db_path)) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                source          TEXT NOT NULL,
                external_id     TEXT NOT NULL,
                type            TEXT NOT NULL,
                title           TEXT NOT NULL,
                lat             REAL NOT NULL,
                lon             REAL NOT NULL,
                date            TEXT NOT NULL,   -- ISO 8601 UTC, sorts correctly as text
                magnitude       REAL,
                magnitude_label TEXT,
                severity        REAL NOT NULL DEFAULT 0.2,
                deaths          INTEGER,
                url             TEXT,
                UNIQUE (source, external_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_date ON events(date)")
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")


def save_events(events: list[NaturalDisaster], db_path: str = DEFAULT_DB_PATH) -> int:
    """Insert new events and refresh existing ones (fires move, magnitudes get revised).
    Returns how many events were new."""
    placeholders = ", ".join("?" for _ in COLUMNS)
    updates = ", ".join(f"{c} = excluded.{c}" for c in COLUMNS if c not in ("source", "external_id"))
    with closing(connect(db_path)) as conn, conn:
        before = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        conn.executemany(
            f"INSERT INTO events ({', '.join(COLUMNS)}) VALUES ({placeholders}) "
            f"ON CONFLICT (source, external_id) DO UPDATE SET {updates}",
            [tuple(getattr(e, c) for c in COLUMNS) for e in events],
        )
        after = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('updated_at', ?)",
            (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),),
        )
    return after - before


def get_events(db_path: str = DEFAULT_DB_PATH, since: str | None = None) -> list[dict]:
    query = f"SELECT id, {', '.join(COLUMNS)} FROM events"
    params: tuple = ()
    if since:
        query += " WHERE date >= ?"
        params = (since,)
    query += " ORDER BY date DESC"
    with closing(connect(db_path)) as conn:
        return [dict(row) for row in conn.execute(query, params)]


def get_updated_at(db_path: str = DEFAULT_DB_PATH) -> str | None:
    with closing(connect(db_path)) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = 'updated_at'").fetchone()
    return row[0] if row else None
