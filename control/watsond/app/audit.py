"""Small SQLite audit log for Watson control actions."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DB_PATH = Path(
    os.environ.get(
        "WATSON_DB_PATH",
        str(Path(os.environ.get("DATA_ROOT", "/srv/221B-data")) / "watsond" / "watsond.db"),
    )
)


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    try:
        DB_PATH.chmod(0o600)
    except OSError:
        # A read-only or platform-specific filesystem may reject chmod.
        pass
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            service TEXT,
            success INTEGER NOT NULL,
            detail TEXT NOT NULL
        )
        """
    )
    connection.commit()
    return connection


def record(
    *,
    actor: str,
    action: str,
    service: str | None,
    success: bool,
    detail: str,
) -> None:
    connection = _connect()
    try:
        connection.execute(
            """
            INSERT INTO audit_log
                (created_at, actor, action, service, success, detail)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                actor,
                action,
                service,
                int(success),
                detail,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def recent(limit: int = 50) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 200))
    connection = _connect()
    try:
        rows = connection.execute(
            """
            SELECT id, created_at, actor, action, service, success, detail
            FROM audit_log
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()
