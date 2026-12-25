"""SQLite 持久化：设备台账与借还登记的本地副本。

关键约束由数据库自己也把关：同一资产最多只能有一条未点收记录，
因此"没收回来就不能再借"即使代码写漏了也写不进库。
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import config

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS meta (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS assets (
        asset_id      TEXT PRIMARY KEY,
        name          TEXT NOT NULL,
        model         TEXT NOT NULL,
        home_location TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS records (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        book_ref       TEXT,
        asset_id       TEXT NOT NULL REFERENCES assets(asset_id),
        borrower       TEXT NOT NULL,
        purpose        TEXT NOT NULL DEFAULT '',
        lend_at        TEXT NOT NULL,
        lend_teacher   TEXT NOT NULL,
        due_date       TEXT,
        return_at      TEXT,
        return_teacher TEXT,
        origin         TEXT NOT NULL DEFAULT '登记簿',
        created_at     TEXT NOT NULL
    )
    """,
    # 一件设备同一时刻只能有一条未点收记录
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_records_open"
    " ON records(asset_id) WHERE return_at IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_records_asset ON records(asset_id, lend_at)",
    "CREATE INDEX IF NOT EXISTS ix_records_borrower ON records(borrower)",
)


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    target = Path(path or config.DB_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def session(path: Path | str | None = None):
    """一次请求/一次脚本用一条连接，正常结束即提交。"""
    conn = connect(path)
    try:
        init_schema(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    for statement in SCHEMA:
        conn.execute(statement)
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
