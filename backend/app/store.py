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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS clip_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                job_id TEXT NOT NULL,
                clip_index INTEGER NOT NULL,
                category TEXT NOT NULL DEFAULT 'general',
                rating INTEGER NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                hook TEXT NOT NULL DEFAULT '',
                transcript TEXT NOT NULL DEFAULT '',
                duration REAL NOT NULL DEFAULT 0,
                UNIQUE(job_id, clip_index)
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_feedback_category ON clip_feedback(category, rating)"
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


def update_clip(job_id: str, index: int, **fields: Any) -> dict[str, Any] | None:
    """Patch one clip from the latest job row without losing concurrent edits."""
    with _lock, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        clips = list(_row_to_job(row).get("clips") or [])
        target = next((c for c in clips if int(c.get("index", -1)) == index), None)
        if target is None:
            return None
        target.update(fields)
        conn.execute("UPDATE jobs SET clips = ? WHERE id = ?", (json.dumps(clips), job_id))
        return target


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
        # Rated clips are taste references for future jobs, so they outlive the
        # project they came from. Only the project row goes away.
    return deleted


def rate_clip(job_id: str, index: int, rating: int) -> dict[str, Any] | None:
    """Save a 1-5 star rating for one clip and mirror it onto the job's clip.

    A rating of 0 clears it. Ratings are also copied into `clip_feedback` so
    later projects in the same category can be prompted with what the creator
    liked and disliked.
    """
    rating = max(0, min(5, int(rating)))
    with _lock, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        job = _row_to_job(row)
        clips = list(job.get("clips") or [])
        target = next((c for c in clips if int(c.get("index", -1)) == index), None)
        if target is None:
            return None
        target["rating"] = rating
        conn.execute("UPDATE jobs SET clips = ? WHERE id = ?", (json.dumps(clips), job_id))

        category = str((job.get("options") or {}).get("category") or "general")
        if rating <= 0:
            conn.execute(
                "DELETE FROM clip_feedback WHERE job_id = ? AND clip_index = ?",
                (job_id, index),
            )
        else:
            conn.execute(
                """INSERT INTO clip_feedback
                   (created_at, job_id, clip_index, category, rating, title, hook, transcript, duration)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(job_id, clip_index) DO UPDATE SET
                     created_at = excluded.created_at,
                     category = excluded.category,
                     rating = excluded.rating,
                     title = excluded.title,
                     hook = excluded.hook,
                     transcript = excluded.transcript,
                     duration = excluded.duration""",
                (
                    time.time(), job_id, index, category, rating,
                    str(target.get("title") or "")[:120],
                    str(target.get("hook") or "")[:120],
                    str(target.get("transcript") or "")[:800],
                    float(target.get("duration") or 0),
                ),
            )
    return {"clip_index": index, "rating": rating, "category": category}


def feedback_examples(category: str, limit: int = 6) -> list[dict[str, Any]]:
    """The creator's strongest likes and dislikes for a category, newest first."""
    per_side = max(1, limit // 2)
    with _lock, _connect() as conn:
        rows = conn.execute(
            """WITH ranked AS (
                   SELECT clip_feedback.*,
                          ROW_NUMBER() OVER (
                              PARTITION BY rating >= 4
                              ORDER BY CASE WHEN rating >= 4 THEN rating END DESC,
                                       CASE WHEN rating <= 2 THEN rating END ASC,
                                       created_at DESC
                          ) AS sample_rank
                   FROM clip_feedback
                   WHERE category = ? AND (rating >= 4 OR rating <= 2)
               ),
               balanced AS (
                   SELECT * FROM ranked WHERE sample_rank <= ?
               ),
               remaining AS (
                   SELECT * FROM ranked WHERE sample_rank > ?
                   ORDER BY rating DESC, created_at DESC
                   LIMIT max(0, ? - (SELECT COUNT(*) FROM balanced))
               ),
               selected AS (
                   SELECT id, created_at, job_id, clip_index, category, rating,
                          title, hook, transcript, duration FROM balanced
                   UNION ALL
                   SELECT id, created_at, job_id, clip_index, category, rating,
                          title, hook, transcript, duration FROM remaining
               )
               SELECT * FROM selected ORDER BY created_at DESC LIMIT ?""",
            (category, per_side, per_side, limit, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def feedback_counts() -> dict[str, int]:
    with _lock, _connect() as conn:
        rows = conn.execute(
            "SELECT category, COUNT(*) AS total FROM clip_feedback GROUP BY category"
        ).fetchall()
    return {str(r["category"]): int(r["total"]) for r in rows}


def mark_interrupted() -> None:
    """Jobs left mid-flight from a previous run can't be resumed."""
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE jobs SET status='error', error='Server restarted before this job finished. Try again.'"
            " WHERE status IN ('queued','processing')"
        )


