"""SQLite storage for jobs and their per-lead results."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path("data/sales_intel.sqlite3")


@contextmanager
def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init():
    with _connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL,
            total INTEGER NOT NULL, completed INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS briefs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
            lead TEXT NOT NULL, status TEXT NOT NULL, website TEXT,
            brief_json TEXT, error TEXT, created_at TEXT NOT NULL,
            FOREIGN KEY(job_id) REFERENCES jobs(id)
        );
        CREATE INDEX IF NOT EXISTS idx_briefs_job ON briefs(job_id);
        """)


def create_job(job_id, leads):
    stamp = datetime.now(timezone.utc).isoformat()
    with _connect() as db:
        db.execute("INSERT INTO jobs(id,created_at,status,total) VALUES(?,?,?,?)", (job_id, stamp, "running", len(leads)))
        db.executemany("INSERT INTO briefs(job_id,lead,status,created_at) VALUES(?,?,?,?)", [(job_id, lead, "pending", stamp) for lead in leads])


def next_pending(job_id):
    with _connect() as db:
        row = db.execute("SELECT id,lead FROM briefs WHERE job_id=? AND status='pending' ORDER BY id LIMIT 1", (job_id,)).fetchone()
        return dict(row) if row else None


def save_result(job_id, brief_id, status, website=None, brief=None, error=None):
    with _connect() as db:
        db.execute("UPDATE briefs SET status=?,website=?,brief_json=?,error=? WHERE id=?", (status, website, json.dumps(brief) if brief else None, error, brief_id))
        db.execute("UPDATE jobs SET completed=completed+1 WHERE id=?", (job_id,))


def finish_job(job_id):
    with _connect() as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id=?", (job_id,))


def get_job(job_id):
    with _connect() as db:
        job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return None
        rows = db.execute("SELECT id,lead,status,website,brief_json,error FROM briefs WHERE job_id=? ORDER BY id", (job_id,)).fetchall()
        result = dict(job)
        result["briefs"] = [{**dict(row), "brief": json.loads(row["brief_json"]) if row["brief_json"] else None} for row in rows]
        for row in result["briefs"]:
            del row["brief_json"]
        return result


def list_jobs(limit=20):
    with _connect() as db:
        return [dict(row) for row in db.execute("SELECT id,created_at,status,total,completed FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()]
