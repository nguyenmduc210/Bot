from __future__ import annotations

import asyncio
import logging
import urllib.parse
from pathlib import Path
from typing import Any

import yt_dlp

from logging_setup import log_extra
from models import BotError, DownloadBackend, DownloadPlan, ErrorCode, MediaInfo, MediaKind, Platform, SendMethod, SessionData
from providers.base import BaseProvider
from providers.common import best_thumbnail, build_download_base_options, build_extract_options
from utils.files import sanitize_filename
from utils.formatters import ellipsize, escape_html, format_duration


_FB_DOMAINS = (
    "facebook.com",
    "fb.com",
    "fb.watch",
    "m.facebook.com",
    "www.facebook.com",
)
_FB_COOKIE_DOMAINS = ("facebook.com", "fb.com", "messenger.com")
logger = logging.getLogger(__name__)


class FacebookProvider(BaseProvider):
    @property
    def key(self) -> str:
        return Platform.FACEBOOK.value

    def supports(self, url: str) -> bool:
        lowered = url.lower()
        return any(domain in lowered for domain in _FB_DOMAINS)

    async def extract_info(self, url: str, *, user_id: int) -> MediaInfo:
        cookie_path, cookie_scope = self._resolve_cookie_path(user_id)
        prefer_cookie = _is_story_url(url)
        used_cookie = False
        self._log_cookie_resolution(
            user_id=user_id,
            action="extract_info",
            cookie_path=cookie_path,
            cookie_scope=cookie_scope,
            reason="story" if prefer_cookie else "default",
        )
        try:
            info = await asyncio.to_thread(_extract_facebook_info_sync, url, cookie_path if prefer_cookie else None)
            used_cookie = prefer_cookie and cookie_path is not None
        except yt_dlp.utils.DownloadError as exc:
            if cookie_path and not used_cookie and _should_retry_with_cookie(url, exc):
                try:
                    info = await asyncio.to_thread(_extract_facebook_info_sync, url, cookie_path)
                    used_cookie = True
                    self._log_cookie_resolution(
                        user_id=user_id,
                        action="extract_info_retry",
                        cookie_path=cookie_path,
                        cookie_scope=cookie_scope,
                        reason="private_or_login",
                    )
                except yt_dlp.utils.DownloadError as retry_exc:
                    raise _map_facebook_error(
                        retry_exc,
                        story_url=prefer_cookie,
                        cookie_available=True,
                    ) from retry_exc
            else:
                raise _map_facebook_error(
                    exc,
                    story_url=prefer_cookie,
                    cookie_available=cookie_path is not None,
                ) from exc
        if not info:
            raise BotError(ErrorCode.EXTRACTOR_FAILED, "Không thể lấy thông tin nội dung Facebook.")
        if info.get("is_live"):
            raise BotError(ErrorCode.EXTRACTOR_FAILED, "Bot chưa hỗ trợ livestream Facebook đang diễn ra.")
        return MediaInfo(
            provider=Platform.FACEBOOK,
            source_url=info.get("webpage_url", url),
            title=info.get("title") or info.get("description", "")[:80] or "Nội dung Facebook",
            full_caption=info.get("description") or info.get("title"),
            uploader=info.get("uploader") or info.get("channel") or "Không rõ",
            duration=info.get("duration"),
            thumbnail=best_thumbnail(info),
            view_count=info.get("view_count"),
            upload_date=info.get("upload_date"),
            is_live=bool(info.get("is_live")),
            media_kind=MediaKind.VIDEO,
            available_actions=["fbv", "fba", "fbdoc"],
            extra={
                "facebook_cookie_used": used_cookie,
                "facebook_cookie_scope": cookie_scope if used_cookie else "none",
            },
        )

    def build_download_options(
        self,
        *,
        action: str,
        session: SessionData,
        output_dir: Path,
        item_index: int | None = None,
    ) -> DownloadPlan:
        del item_index
        output_dir.mkdir(parents=True, exist_ok=True)
        media = session.media_info
        title = media.title
        cookie_path = self._cookie_path_for_session(session)
        options = build_download_base_options(output_dir=output_dir, cookiefile=cookie_path)
        filename_base = sanitize_filename(title)
        caption_prefix = "📁" if action == "fbdoc" else ("🎵" if action == "fba" else "📹")
        caption = (
            f"{caption_prefix} <b>{escape_html(ellipsize(title, 80))}</b>\n"
            f"👤 {escape_html(media.uploader or 'Không rõ')}\n"
            f"⏱️ {escape_html(format_duration(media.duration))}"
        )
        if action in {"fbv", "fbdoc"}:
            options.update(
                {
                    "format": (
                        "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]"
                        "/bestvideo[height<=1080]+bestaudio"
                        "/best[height<=1080]"
                        "/best"
                    ),
                    "merge_output_format": "mp4",
                }
            )
            return DownloadPlan(
                action=action,
                provider=Platform.FACEBOOK,
                backend=DownloadBackend.YT_DLP,
                send_method=SendMethod.DOCUMENT if action == "fbdoc" else SendMethod.VIDEO,
                source_url=session.source_url,
                output_template=options["outtmpl"],
                ydl_options=options,
                allowed_extensions=(".mp4", ".mkv", ".webm"),
                caption=caption,
                filename_hint=f"{filename_base}.mp4" if action == "fbdoc" else None,
                duration=media.duration,
                supports_streaming=action == "fbv",
            )

        options.update(
            {
                "format": "bestaudio/best",
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "320",
                    },
                    {"key": "FFmpegMetadata", "add_metadata": True},
                ],
            }
        )
        return DownloadPlan(
            action=action,
            provider=Platform.FACEBOOK,
            backend=DownloadBackend.YT_DLP,
            send_method=SendMethod.AUDIO,
            source_url=session.source_url,
            output_template=options["outtmpl"],
            ydl_options=options,
            allowed_extensions=(".mp3", ".m4a", ".webm"),
            caption=caption.replace("📹", "🎵"),
            performer=media.uploader,
            track_title=ellipsize(title, 64),
            duration=media.duration,
        )

    def _cookie_path_for_session(self, session: SessionData) -> Path | None:
        needs_cookie = _is_story_url(session.source_url) or bool(session.media_info.extra.get("facebook_cookie_used"))
        if not needs_cookie:
            return None
        cookie_path, cookie_scope = self._resolve_cookie_path(session.user_id)
        self._log_cookie_resolution(
            user_id=session.user_id,
            action=session.media_info.extra.get("facebook_cookie_used") and "download_cookie_retry" or "download",
            cookie_path=cookie_path,
            cookie_scope=cookie_scope,
            reason="session_requires_cookie",
        )
        return cookie_path

    def _resolve_cookie_path(self, user_id: int) -> tuple[Path | None, str]:
        user_cookie = self.cookie_store.cookie_path(user_id)
        if _cookie_supports_facebook(user_cookie):
            return user_cookie, "user"
        global_cookie = self.settings.facebook_cookie_file
        if _cookie_supports_facebook(global_cookie):
            return global_cookie, "global"
        return None, "none"

    def _log_cookie_resolution(
        self,
        *,
        user_id: int,
        action: str,
        cookie_path: Path | None,
        cookie_scope: str,
        reason: str,
    ) -> None:
        cookie_size = "-"
        if cookie_path and cookie_path.exists():
            try:
                cookie_size = str(cookie_path.stat().st_size)
            except OSError:
                cookie_size = "?"
        logger.info(
            "Resolved Facebook cookie path scope=%s path=%s size=%s reason=%s",
            cookie_scope,
            str(cookie_path) if cookie_path else "-",
            cookie_size,
            reason,
            extra=log_extra(
                user_id=user_id,
                provider=self.key,
                action=action,
                status="cookie_resolved",
            ),
        )


def _extract_facebook_info_sync(url: str, cookiefile: Path | None) -> dict[str, Any]:
    options = build_extract_options(cookiefile=cookiefile)
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


def _map_facebook_error(
    exc: Exception,
    *,
    story_url: bool = False,
    cookie_available: bool = False,
) -> BotError:
    message = str(exc).lower()
    if any(keyword in message for keyword in ("private", "login", "403", "404")):
        if story_url or any(keyword in message for keyword in ("private", "login")):
            if cookie_available:
                return BotError(
                    ErrorCode.PRIVATE_RESTRICTED,
                    "Nội dung Facebook này cần cookie đăng nhập hợp lệ hoặc cookie hiện tại chưa đủ quyền truy cập.",
                )
            return BotError(
                ErrorCode.PRIVATE_RESTRICTED,
                "Stories/video riêng tư Facebook này cần cookie đăng nhập. Hãy gửi cookies.txt Facebook rồi thử lại.",
            )
        return BotError(
            ErrorCode.PRIVATE_RESTRICTED,
            "Nội dung Facebook này đang riêng tư hoặc yêu cầu đăng nhập.",
        )
    return BotError(
        ErrorCode.EXTRACTOR_FAILED,
        "Không thể phân tích liên kết Facebook này.",
    )


def _should_retry_with_cookie(url: str, exc: Exception) -> bool:
    if _is_story_url(url):
        return True
    message = str(exc).lower()
    return any(keyword in message for keyword in ("private", "login", "403", "404"))


def _is_story_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.lower()
    query = urllib.parse.parse_qs(parsed.query)
    return "/stories/" in path or path.endswith("/story.php") or "story_fbid" in query


def _cookie_supports_facebook(cookie_path: Path | None) -> bool:
    if cookie_path is None or not cookie_path.is_file():
        return False
    try:
        for raw_line in cookie_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            domain = parts[0].lstrip(".").lower()
            if any(domain == marker or domain.endswith(f".{marker}") for marker in _FB_COOKIE_DOMAINS):
                return True
    except OSError:
        return False
    return False
