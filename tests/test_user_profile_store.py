from __future__ import annotations

import asyncio

import pytest

from services.user_profile_store import UserProfileStore


@pytest.mark.parametrize(
    ("preference", "expected"),
    [
        ("auto", "auto"),
        ("document", "document"),
        ("video", "video"),
        ("audio", "audio"),
    ],
)
def test_user_profile_store_saves_output_preference(tmp_path, preference: str, expected: str) -> None:
    store = UserProfileStore(tmp_path / "state.sqlite3")

    async def run() -> None:
        profile = await store.touch_user(123, "Demo User")
        assert profile.display_name == "Demo User"
        assert profile.preferred_output == "auto"

        updated = await store.set_preferred_output(123, preference)
        assert updated.preferred_output == expected

    asyncio.run(run())


def test_user_profile_store_records_requests_and_results(tmp_path) -> None:
    store = UserProfileStore(tmp_path / "state.sqlite3")

    async def run() -> None:
        await store.touch_user(123, "Demo User")
        requested = await store.record_request(123, platform="youtube")
        assert requested.request_count == 1
        assert requested.last_platform == "youtube"

        succeeded = await store.record_download_result(123, platform="youtube", action="yta", success=True)
        assert succeeded.successful_downloads == 1
        assert succeeded.failed_downloads == 0
        assert succeeded.last_action == "yta"

        failed = await store.record_download_result(123, platform="youtube", action="ytv", success=False)
        assert failed.successful_downloads == 1
        assert failed.failed_downloads == 1
        assert failed.last_action == "ytv"

    asyncio.run(run())


def test_user_profile_store_rejects_invalid_preference(tmp_path) -> None:
    store = UserProfileStore(tmp_path / "state.sqlite3")

    async def run() -> None:
        await store.touch_user(123, "Demo User")
        with pytest.raises(ValueError):
            await store.set_preferred_output(123, "zip")

    asyncio.run(run())
