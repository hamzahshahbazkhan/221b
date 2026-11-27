"""SQLite-backed job queue for research and build work.

One table, one file, no external broker. The queue is written by ``watsond``
and consumed by the research worker through the HTTP API, so the database has
a single writer and workers never need filesystem access to it.
"""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


DB_PATH = Path(
    os.environ.get(
        "WATSON_JOBS_DB_PATH",
        str(
            Path(os.environ.get("DATA_ROOT", "/srv/221B-data"))
            / "watsond"
            / "jobs.db"
        ),
    )
)

KINDS = ("shallow", "deep", "verydeep")
STATUSES = ("queued", "running", "done", "failed")
FINAL_STATUSES = ("done", "failed")
CATEGORY_RE = re.compile(r"^[a-z0-9][a-z0-9-]*(/[a-z0-9][a-z0-9-]*)*$")

MAX_PROMPT = 2000
MAX_CATEGORY = 120
STALE_MINUTES = 30

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    role        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    category    TEXT NOT NULL,
    prompt      TEXT NOT NULL,
    chat_id     INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '',
    url         TEXT NOT NULL DEFAULT '',
    attempts    INTEGER NOT NULL DEFAULT 0,
    notified    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    started_at  TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs(status, created_at);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=5000")
    # Idempotent and cheap; keeps the table present after a data restore or a
    # DB_PATH change without a separate migration step.
    connection.executescript(_SCHEMA)
    return connection


@contextmanager
def _session():
    """Commit on success and always close the SQLite connection."""

    connection = _connect()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def validate(kind: str, category: str, prompt: str) -> None:
    """Raise ``ValueError`` when a job would be unusable."""

    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    if not isinstance(category, str) or not CATEGORY_RE.match(category):
        raise ValueError("category must look like hobby/cubing/f2l")
    if len(category) > MAX_CATEGORY:
        raise ValueError(f"category is longer than {MAX_CATEGORY} characters")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must not be empty")
    if len(prompt) > MAX_PROMPT:
        raise ValueError(f"prompt is longer than {MAX_PROMPT} characters")


def enqueue(
    role: str,
    kind: str,
    category: str,
    prompt: str,
    chat_id: int = 0,
) -> dict[str, Any]:
    """Insert a queued job and return it."""

    validate(kind, category, prompt)
    job_id = secrets.token_hex(4)
    created = _now()
    with _session() as connection:
        connection.execute(
            "INSERT INTO jobs (id, role, kind, category, prompt, chat_id, status, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)",
            (job_id, role, kind, category, prompt.strip(), int(chat_id), created),
        )
    return get(job_id)  # type: ignore[return-value]


def get(job_id: str) -> dict[str, Any] | None:
    with _session() as connection:
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _to_dict(row)


def list_jobs(
    limit: int = 20,
    status: str | None = None,
    role: str | None = None,
) -> list[dict[str, Any]]:
    if status is not None and status not in STATUSES:
        raise ValueError(f"status must be one of: {', '.join(STATUSES)}")
    query = "SELECT * FROM jobs"
    params: list[Any] = []
    filters: list[str] = []
    if status is not None:
        filters.append("status = ?")
        params.append(status)
    if role is not None:
        filters.append("role = ?")
        params.append(role)
    if filters:
        query += " WHERE " + " AND ".join(filters)
    query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    params.append(limit)
    with _session() as connection:
        rows = connection.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def claim(role: str | None = None) -> dict[str, Any] | None:
    """Atomically take the oldest queued job, or return ``None``."""

    connection = _connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        query = "SELECT id FROM jobs WHERE status = 'queued'"
        params: list[Any] = []
        if role is not None:
            query += " AND role = ?"
            params.append(role)
        query += " ORDER BY created_at, rowid LIMIT 1"
        row = connection.execute(query, params).fetchone()
        if row is None:
            connection.rollback()
            return None
        job_id = row["id"]
        connection.execute(
            "UPDATE jobs SET status = 'running', started_at = ?, attempts = attempts + 1"
            " WHERE id = ?",
            (_now(), job_id),
        )
        connection.commit()
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _to_dict(row)
    finally:
        connection.close()


def set_progress(job_id: str, detail: str) -> dict[str, Any] | None:
    with _session() as connection:
        connection.execute(
            "UPDATE jobs SET detail = ? WHERE id = ? AND status = 'running'",
            (detail[:500], job_id),
        )
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _to_dict(row)


def finish(
    job_id: str,
    status: str,
    detail: str = "",
    url: str = "",
) -> dict[str, Any] | None:
    """Complete a running job. Only ``done`` and ``failed`` are accepted."""

    if status not in FINAL_STATUSES:
        raise ValueError(f"final status must be one of: {', '.join(FINAL_STATUSES)}")
    with _session() as connection:
        connection.execute(
            "UPDATE jobs SET status = ?, detail = ?, url = ?, finished_at = ?"
            " WHERE id = ? AND status = 'running'",
            (status, detail[:500], url[:500], _now(), job_id),
        )
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _to_dict(row)


def acknowledge(job_id: str) -> dict[str, Any] | None:
    """Mark a finished job as announced, so a restart does not repeat it."""

    with _session() as connection:
        connection.execute(
            "UPDATE jobs SET notified = 1 WHERE id = ? AND status IN ('done', 'failed')",
            (job_id,),
        )
        row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _to_dict(row)


def requeue_stale(minutes: int = STALE_MINUTES, role: str | None = None) -> int:
    """Return jobs stuck in ``running`` to the queue after a crash."""

    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(
        timespec="seconds"
    )
    with _session() as connection:
        query = (
            "UPDATE jobs SET status = 'queued', started_at = NULL,"
            " detail = 'requeued after a stale run'"
            " WHERE status = 'running' AND COALESCE(started_at, created_at) < ?"
        )
        params: list[Any] = [cutoff]
        if role is not None:
            query += " AND role = ?"
            params.append(role)
        cursor = connection.execute(query, params)
        return cursor.rowcount
