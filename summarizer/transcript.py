#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
YouTube 字幕回退：当 yt-dlp 取不到字幕时，用 youtube_transcript_api 再试一次。

youtube_transcript_api 走的是 YouTube 的时间轴字幕接口，
偶尔能拿到 yt-dlp 拿不到的自动字幕，作为兜底。
"""

from __future__ import annotations

import re
from typing import Optional

_YT_ID = re.compile(
    r"(?:v=|/shorts/|youtu\.be/|/embed/)([A-Za-z0-9_-]{11})"
)


def extract_youtube_id(url: str) -> Optional[str]:
    m = _YT_ID.search(url)
    return m.group(1) if m else None


def fetch_youtube_transcript(url: str) -> tuple[str, str, bool]:
    """
    返回 (纯文本, 语言, 是否自动生成)；失败抛 RuntimeError。

    兼容 youtube_transcript_api 新旧两套 API。
    """
    video_id = extract_youtube_id(url)
    if not video_id:
        raise RuntimeError("无法从链接中解析 YouTube 视频 ID")

    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError as exc:
        raise RuntimeError("缺少 youtube-transcript-api") from exc

    langs = ["zh-Hans", "zh-Hant", "zh", "zh-CN", "en"]

    # 新版 (>=1.0)：实例方法 .list() / .fetch()
    if hasattr(YouTubeTranscriptApi, "list"):
        api = YouTubeTranscriptApi()
        transcript_list = api.list(video_id)
        try:
            tr = transcript_list.find_manually_created_transcript(langs)
            is_auto = False
        except Exception:
            tr = transcript_list.find_generated_transcript(langs)
            is_auto = True
        fetched = tr.fetch()
        snippets = getattr(fetched, "snippets", fetched)
        text = "\n".join(s.text.strip() for s in snippets if s.text.strip())
        return text, tr.language_code, is_auto

    # 旧版：类方法 get_transcript
    data = YouTubeTranscriptApi.get_transcript(video_id, languages=langs)
    text = "\n".join(d["text"].strip() for d in data if d["text"].strip())
    return text, langs[0], True
