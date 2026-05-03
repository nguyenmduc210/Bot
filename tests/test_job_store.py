from __future__ import annotations

import asyncio

from services.job_store import JobStore


def test_job_store_tracks_preview_running_completed_history(tmp_path) -> None:
    store = JobStore(tmp_path / "state.sqlite3")

    async def run() -> None:
        preview = await store.create_preview(
            job_id="job123",
            user_id=100,
            platform="youtube",
            title="Demo Video",
            source_url="https://youtu.be/demo",
        )
        assert preview.status == "preview"
        assert preview.action is None

        running = await store.mark_started("job123", action="yta")
        assert running is not None
        assert running.status == "running"
        assert running.action == "yta"

        completed = await store.mark_completed("job123", bytes_sent=2048)
        assert completed is not None
        assert completed.status == "completed"
        assert completed.bytes_sent == 2048
        assert completed.completed_at is not None

        history = await store.list_recent_for_user(100, limit=5)
        assert len(history) == 1
        assert history[0].job_id == "job123"

    asyncio.run(run())


def test_job_store_tracks_failed_job(tmp_path) -> None:
    store = JobStore(tmp_path / "state.sqlite3")

    async def run() -> None:
        await store.create_preview(
            job_id="job456",
            user_id=100,
            platform="tiktok",
            title="Demo TikTok",
            source_url="https://tiktok.com/@demo/video/1",
        )
        failed = await store.mark_failed(
            "job456",
            error_code="download_failed",
            error_message="Không thể tải file.",
        )
        assert failed is not None
        assert failed.status == "failed"
        assert failed.error_code == "download_failed"
        assert failed.error_message == "Không thể tải file."

    asyncio.run(run())
