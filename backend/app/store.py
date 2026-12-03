from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Any

from .config import DB_PATH

_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                created_at REAL NOT NULL,
                status TEXT NOT NULL,
                stage TEXT NOT NULL DEFAULT '',
                progress REAL NOT NULL DEFAULT 0,
                source_kind TEXT NOT NULL DEFAULT '',
                source_url TEXT NOT NULL DEFAULT '',
                source_path TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                duration REAL NOT NULL DEFAULT 0,
                options TEXT NOT NULL DEFAULT '{}',
                clips TEXT NOT NULL DEFAULT '[]',
                error TEXT NOT NULL DEFAULT '',
                log TEXT NOT NULL DEFAULT '[]'
            )
            """
        )


def new_job(options: dict[str, Any], source_kind: str, source_url: str = "") -> dict[str, Any]:
    job = {
        "id": uuid.uuid4().hex[:12],
        "created_at": time.time(),
        "status": "queued",
        "stage": "Waiting to start",
        "progress": 0.0,
        "source_kind": source_kind,
        "source_url": source_url,
        "source_path": "",
        "title": "",
        "duration": 0.0,
        "options": options,
        "clips": [],
        "error": "",
        "log": [],
    }
    with _lock, _connect() as conn:
        conn.execute(
            """INSERT INTO jobs (id, created_at, status, stage, progress, source_kind,
               source_url, source_path, title, duration, options, clips, error, log)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job["id"], job["created_at"], job["status"], job["stage"], job["progress"],
                job["source_kind"], job["source_url"], job["source_path"], job["title"],
                job["duration"], json.dumps(job["options"]), json.dumps(job["clips"]),
                job["error"], json.dumps(job["log"]),
            ),
        )
    return job


def _row_to_job(row: sqlite3.Row) -> dict[str, Any]:
    job = dict(row)
    for key in ("options", "clips", "log"):
        try:
            job[key] = json.loads(job[key])
        except (json.JSONDecodeError, TypeError):
            job[key] = [] if key != "options" else {}
    return job


def get_job(job_id: str) -> dict[str, Any] | None:
    with _lock, _connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _row_to_job(row) if row else None


def list_jobs(limit: int = 100) -> list[dict[str, Any]]:
    with _lock, _connect() as conn:
        rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [_row_to_job(r) for r in rows]


_COLUMNS = {
    "status", "stage", "progress", "source_path", "title", "duration",
    "options", "clips", "error", "log",
}


def update_job(job_id: str, **fields: Any) -> None:
    fields = {k: v for k, v in fields.items() if k in _COLUMNS}
    if not fields:
        return
    encoded = {
        k: json.dumps(v) if k in ("options", "clips", "log") else v for k, v in fields.items()
    }
    assignments = ", ".join(f"{k} = ?" for k in encoded)
    with _lock, _connect() as conn:
        conn.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", (*encoded.values(), job_id))


def append_log(job_id: str, message: str) -> None:
    job = get_job(job_id)
    if not job:
        return
    log = job["log"][-49:] + [{"at": time.time(), "message": message}]
    update_job(job_id, log=log)


def delete_job(job_id: str) -> bool:
    with _lock, _connect() as conn:
        cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        deleted = cur.rowcount > 0
    return deleted


def mark_interrupted() -> None:
    """Jobs left mid-flight from a previous run can't be resumed."""
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE jobs SET status='error', error='Server restarted before this job finished. Try again.'"
            " WHERE status IN ('queued','processing')"
        )


