from __future__ import annotations

from handlers.messages import _build_keyboard, resolve_preferred_action
from models import MediaInfo, MediaKind, Platform


def test_preview_keyboard_shows_caption_button_when_full_caption_exists() -> None:
    media_info = MediaInfo(
        provider=Platform.TIKTOK,
        source_url="https://www.tiktok.com/@demo/video/1",
        title="Demo",
        full_caption="Day la caption day du",
        media_kind=MediaKind.VIDEO,
        available_actions=["vid", "mus", "tkdoc"],
    )

    keyboard = _build_keyboard(media_info, "job123")

    buttons = [button for row in keyboard.inline_keyboard for button in row]
    assert any(button.callback_data == "cap:job123" for button in buttons)


def test_preview_keyboard_hides_caption_button_for_playlist() -> None:
    media_info = MediaInfo(
        provider=Platform.YOUTUBE,
        source_url="https://www.youtube.com/playlist?list=PL123",
        title="Demo playlist",
        full_caption="Khong can hien o day",
        media_kind=MediaKind.PLAYLIST,
        is_playlist=True,
        available_actions=["ytplv", "ytpla", "ytpldoc"],
    )

    keyboard = _build_keyboard(media_info, "job456")

    buttons = [button for row in keyboard.inline_keyboard for button in row]
    assert all(button.callback_data != "cap:job456" for button in buttons)


def test_preview_keyboard_prioritizes_document_downloads() -> None:
    cases = [
        (
            MediaInfo(
                provider=Platform.YOUTUBE,
                source_url="https://www.youtube.com/watch?v=demo",
                title="Demo YouTube",
                media_kind=MediaKind.VIDEO,
                available_actions=["ytv", "yta", "ytdoc"],
            ),
            "ytdoc:job789",
        ),
        (
            MediaInfo(
                provider=Platform.FACEBOOK,
                source_url="https://www.facebook.com/demo/videos/1",
                title="Demo Facebook",
                media_kind=MediaKind.VIDEO,
                available_actions=["fbv", "fba", "fbdoc"],
            ),
            "fbdoc:job789",
        ),
        (
            MediaInfo(
                provider=Platform.TIKTOK,
                source_url="https://www.tiktok.com/@demo/video/1",
                title="Demo TikTok",
                media_kind=MediaKind.VIDEO,
                available_actions=["vid", "mus", "tkdoc"],
            ),
            "tkdoc:job789",
        ),
    ]

    for media_info, expected_callback in cases:
        keyboard = _build_keyboard(media_info, "job789")

        assert keyboard.inline_keyboard[0][0].callback_data == expected_callback


def test_preview_keyboard_can_show_smart_download_button() -> None:
    media_info = MediaInfo(
        provider=Platform.YOUTUBE,
        source_url="https://www.youtube.com/watch?v=demo",
        title="Demo YouTube",
        media_kind=MediaKind.VIDEO,
        available_actions=["ytv", "yta", "ytdoc"],
    )

    keyboard = _build_keyboard(media_info, "job999", preferred_output="audio")

    assert keyboard.inline_keyboard[0][0].callback_data == "smart:job999"
    assert "Smart Download" in keyboard.inline_keyboard[0][0].text


def test_resolve_preferred_action_uses_user_preference() -> None:
    media_info = MediaInfo(
        provider=Platform.FACEBOOK,
        source_url="https://www.facebook.com/demo/videos/1",
        title="Demo Facebook",
        media_kind=MediaKind.VIDEO,
        available_actions=["fbv", "fba", "fbdoc"],
    )

    assert resolve_preferred_action(media_info, "audio") == "fba"
    assert resolve_preferred_action(media_info, "video") == "fbv"
    assert resolve_preferred_action(media_info, "document") == "fbdoc"
