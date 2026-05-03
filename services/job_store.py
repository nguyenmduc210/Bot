from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from models import JobRecord, utcnow


class JobStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = asyncio.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    platform TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    action TEXT,
                    status TEXT NOT NULL,
                    bytes_sent INTEGER NOT NULL,
                    error_code TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_user_updated ON jobs(user_id, updated_at DESC)")
            conn.commit()

    async def create_preview(
        self,
        *,
        job_id: str,
        user_id: int,
        platform: str,
        title: str,
        source_url: str,
    ) -> JobRecord:
        async with self._lock:
            return await asyncio.to_thread(
                self._create_preview_sync,
                job_id,
                user_id,
                platform,
                title,
                source_url,
            )

    def _create_preview_sync(
        self,
        job_id: str,
        user_id: int,
        platform: str,
        title: str,
        source_url: str,
    ) -> JobRecord:
        now = utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO jobs(
                    job_id, user_id, platform, title, source_url, action, status,
                    bytes_sent, error_code, error_message, created_at, updated_at, completed_at
                )
                VALUES(?, ?, ?, ?, ?, NULL, 'preview', 0, NULL, NULL, ?, ?, NULL)
                """,
                (job_id, user_id, platform, title, source_url, now, now),
            )
            conn.commit()
        return self._get_job_sync(job_id)

    async def mark_started(self, job_id: str, *, action: str) -> JobRecord | None:
        async with self._lock:
            return await asyncio.to_thread(self._mark_started_sync, job_id, action)

    def _mark_started_sync(self, job_id: str, action: str) -> JobRecord | None:
        now = utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET action = ?, status = 'running', updated_at = ?
                WHERE job_id = ?
                """,
                (action, now, job_id),
            )
            conn.commit()
        return self._get_job_optional_sync(job_id)

    async def mark_completed(self, job_id: str, *, bytes_sent: int = 0) -> JobRecord | None:
        async with self._lock:
            return await asyncio.to_thread(self._mark_completed_sync, job_id, bytes_sent)

    def _mark_completed_sync(self, job_id: str, bytes_sent: int) -> JobRecord | None:
        now = utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = 'completed', bytes_sent = bytes_sent + ?, updated_at = ?, completed_at = ?
                WHERE job_id = ?
                """,
                (max(0, bytes_sent), now, now, job_id),
            )
            conn.commit()
        return self._get_job_optional_sync(job_id)

    async def mark_failed(
        self,
        job_id: str,
        *,
        error_code: str,
        error_message: str,
    ) -> JobRecord | None:
        async with self._lock:
            return await asyncio.to_thread(self._mark_failed_sync, job_id, error_code, error_message)

    def _mark_failed_sync(self, job_id: str, error_code: str, error_message: str) -> JobRecord | None:
        now = utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = 'failed', error_code = ?, error_message = ?, updated_at = ?, completed_at = ?
                WHERE job_id = ?
                """,
                (error_code, error_message, now, now, job_id),
            )
            conn.commit()
        return self._get_job_optional_sync(job_id)

    async def list_recent_for_user(self, user_id: int, *, limit: int = 8) -> list[JobRecord]:
        async with self._lock:
            return await asyncio.to_thread(self._list_recent_for_user_sync, user_id, limit)

    def _list_recent_for_user_sync(self, user_id: int, limit: int) -> list[JobRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE user_id = ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (user_id, max(1, limit)),
            ).fetchall()
        return [_row_to_job(row) for row in rows]

    async def get_job(self, job_id: str) -> JobRecord | None:
        async with self._lock:
            return await asyncio.to_thread(self._get_job_optional_sync, job_id)

    def _get_job_optional_sync(self, job_id: str) -> JobRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        return _row_to_job(row)

    def _get_job_sync(self, job_id: str) -> JobRecord:
        job = self._get_job_optional_sync(job_id)
        if job is None:
            raise RuntimeError("Không thể tạo bản ghi job.")
        return job


def _row_to_job(row: sqlite3.Row) -> JobRecord:
    return JobRecord(
        job_id=str(row["job_id"]),
        user_id=int(row["user_id"]),
        platform=str(row["platform"]),
        title=str(row["title"]),
        source_url=str(row["source_url"]),
        action=row["action"],
        status=str(row["status"]),
        bytes_sent=int(row["bytes_sent"]),
        error_code=row["error_code"],
        error_message=row["error_message"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        completed_at=row["completed_at"],
    )
