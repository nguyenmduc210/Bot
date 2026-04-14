from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import yt_dlp

from models import MediaInfo, MediaKind, Platform, SessionData, utcnow
from providers.facebook import FacebookProvider


def _write_cookie(path: Path, domain: str) -> None:
    path.write_text(
        f"# Netscape HTTP Cookie File\n.{domain}\tTRUE\t/\tTRUE\t2147483647\tc_user\ttest\n",
        encoding="utf-8",
    )


def test_facebook_cookie_resolution_ignores_non_facebook_user_cookie(settings, http_client, cookie_store, tmp_path) -> None:
    user_cookie = settings.cookies_dir / "123.txt"
    global_cookie = tmp_path / "facebook.txt"
    _write_cookie(user_cookie, "youtube.com")
    _write_cookie(global_cookie, "facebook.com")
    settings = replace(settings, facebook_cookie_file=global_cookie)

    provider = FacebookProvider(settings, http_client, cookie_store)
    path, scope = provider._resolve_cookie_path(123)

    assert path == global_cookie
    assert scope == "global"


def test_facebook_extract_retries_with_cookie_for_private_video(settings, http_client, cookie_store, monkeypatch) -> None:
    user_cookie = settings.cookies_dir / "321.txt"
    _write_cookie(user_cookie, "facebook.com")
    provider = FacebookProvider(settings, http_client, cookie_store)
    calls: list[Path | None] = []

    def fake_extract(url: str, cookiefile: Path | None) -> dict[str, object]:
        calls.append(cookiefile)
        if len(calls) == 1:
            raise yt_dlp.utils.DownloadError("This video is private and requires login")
        return {
            "webpage_url": url,
            "title": "Private Facebook Video",
            "uploader": "Demo",
            "duration": 42,
        }

    monkeypatch.setattr("providers.facebook._extract_facebook_info_sync", fake_extract)

    media_info = asyncio.run(provider.extract_info("https://www.facebook.com/watch/?v=123", user_id=321))

    assert calls == [None, user_cookie]
    assert media_info.extra["facebook_cookie_used"] is True
    assert media_info.extra["facebook_cookie_scope"] == "user"


def test_facebook_download_uses_cookie_when_session_requires_it(settings, http_client, cookie_store, tmp_path) -> None:
    user_cookie = settings.cookies_dir / "555.txt"
    _write_cookie(user_cookie, "facebook.com")
    provider = FacebookProvider(settings, http_client, cookie_store)
    now = utcnow()
    media_info = MediaInfo(
        provider=Platform.FACEBOOK,
        source_url="https://www.facebook.com/watch/?v=555",
        title="Private Facebook Video",
        media_kind=MediaKind.VIDEO,
        extra={"facebook_cookie_used": True},
    )
    session = SessionData(
        job_id="fb-job",
        user_id=555,
        provider=Platform.FACEBOOK,
        source_url=media_info.source_url,
        media_info=media_info,
        created_at=now,
        expires_at=now + timedelta(minutes=30),
    )

    plan = provider.build_download_options(action="fbv", session=session, output_dir=tmp_path / "out")

    assert plan.ydl_options["cookiefile"] == str(user_cookie)
