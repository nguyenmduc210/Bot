from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from models import UserProfile, utcnow


VALID_OUTPUT_PREFERENCES = {"auto", "document", "video", "audio"}


class UserProfileStore:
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
                CREATE TABLE IF NOT EXISTS user_profiles (
                    user_id INTEGER PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    preferred_output TEXT NOT NULL,
                    last_platform TEXT,
                    last_action TEXT,
                    request_count INTEGER NOT NULL,
                    successful_downloads INTEGER NOT NULL,
                    failed_downloads INTEGER NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    async def touch_user(self, user_id: int, display_name: str | None = None) -> UserProfile:
        async with self._lock:
            return await asyncio.to_thread(self._touch_user_sync, user_id, display_name)

    def _touch_user_sync(self, user_id: int, display_name: str | None) -> UserProfile:
        now = utcnow().isoformat()
        name = (display_name or "bạn").strip() or "bạn"
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO user_profiles(
                        user_id, display_name, preferred_output, last_platform, last_action,
                        request_count, successful_downloads, failed_downloads, first_seen_at, last_seen_at
                    )
                    VALUES(?, ?, 'auto', NULL, NULL, 0, 0, 0, ?, ?)
                    """,
                    (user_id, name, now, now),
                )
            else:
                conn.execute(
                    """
                    UPDATE user_profiles
                    SET display_name = ?, last_seen_at = ?
                    WHERE user_id = ?
                    """,
                    (name, now, user_id),
                )
            conn.commit()
        return self._get_profile_sync(user_id)

    async def record_request(self, user_id: int, *, platform: str | None = None) -> UserProfile:
        async with self._lock:
            return await asyncio.to_thread(self._record_request_sync, user_id, platform)

    def _record_request_sync(self, user_id: int, platform: str | None) -> UserProfile:
        self._ensure_profile_sync(user_id)
        now = utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE user_profiles
                SET request_count = request_count + 1,
                    last_platform = COALESCE(?, last_platform),
                    last_seen_at = ?
                WHERE user_id = ?
                """,
                (platform, now, user_id),
            )
            conn.commit()
        return self._get_profile_sync(user_id)

    async def set_preferred_output(self, user_id: int, preferred_output: str) -> UserProfile:
        value = preferred_output.strip().lower()
        if value not in VALID_OUTPUT_PREFERENCES:
            raise ValueError("Tuỳ chọn định dạng không hợp lệ.")
        async with self._lock:
            return await asyncio.to_thread(self._set_preferred_output_sync, user_id, value)

    def _set_preferred_output_sync(self, user_id: int, preferred_output: str) -> UserProfile:
        self._ensure_profile_sync(user_id)
        now = utcnow().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE user_profiles
                SET preferred_output = ?, last_seen_at = ?
                WHERE user_id = ?
                """,
                (preferred_output, now, user_id),
            )
            conn.commit()
        return self._get_profile_sync(user_id)

    async def record_download_result(
        self,
        user_id: int,
        *,
        platform: str,
        action: str,
        success: bool,
    ) -> UserProfile:
        async with self._lock:
            return await asyncio.to_thread(self._record_download_result_sync, user_id, platform, action, success)

    def _record_download_result_sync(self, user_id: int, platform: str, action: str, success: bool) -> UserProfile:
        self._ensure_profile_sync(user_id)
        now = utcnow().isoformat()
        counter = "successful_downloads" if success else "failed_downloads"
        with self._connect() as conn:
            conn.execute(
                f"""
                UPDATE user_profiles
                SET last_platform = ?,
                    last_action = ?,
                    {counter} = {counter} + 1,
                    last_seen_at = ?
                WHERE user_id = ?
                """,
                (platform, action, now, user_id),
            )
            conn.commit()
        return self._get_profile_sync(user_id)

    async def get_profile(self, user_id: int) -> UserProfile | None:
        async with self._lock:
            return await asyncio.to_thread(self._get_profile_optional_sync, user_id)

    def _ensure_profile_sync(self, user_id: int) -> None:
        if self._get_profile_optional_sync(user_id) is not None:
            return
        self._touch_user_sync(user_id, None)

    def _get_profile_optional_sync(self, user_id: int) -> UserProfile | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            return None
        return _row_to_profile(row)

    def _get_profile_sync(self, user_id: int) -> UserProfile:
        profile = self._get_profile_optional_sync(user_id)
        if profile is None:
            raise RuntimeError("Không thể khởi tạo hồ sơ người dùng.")
        return profile


def _row_to_profile(row: sqlite3.Row) -> UserProfile:
    return UserProfile(
        user_id=int(row["user_id"]),
        display_name=str(row["display_name"]),
        preferred_output=str(row["preferred_output"]),
        last_platform=row["last_platform"],
        last_action=row["last_action"],
        request_count=int(row["request_count"]),
        successful_downloads=int(row["successful_downloads"]),
        failed_downloads=int(row["failed_downloads"]),
        first_seen_at=row["first_seen_at"],
        last_seen_at=row["last_seen_at"],
    )
