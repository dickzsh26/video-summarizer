#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
字幕抓取模块：基于 yt-dlp 统一处理 Bilibili 与 YouTube。

流程：
1. 用 yt-dlp 提取视频元数据（标题、时长、UP主/频道等）与字幕清单；
2. 按语言优先级挑选最佳字幕轨（人工字幕 > 自动字幕，中文 > 英文）；
3. 下载字幕原文并解析为纯文本。

设计取舍：
- 不下载音视频文件，只取字幕，速度快且合规。
- YouTube 自动字幕用 yt-dlp 的 `automatic_captions`；若失败，
  上层可回退到 youtube_transcript_api（见 transcript.py）。
- B站的 AI 字幕 yt-dlp 抓不到，改走 B站播放器接口直连（见 bilibili.py），
  需要 SESSDATA 登录态（从 cookies.txt 读取）。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Optional

import requests

# 带浏览器 UA，避免 YouTube 对裸 requests 返回 429。
_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

try:
    from yt_dlp import YoutubeDL
except ImportError as exc:  # pragma: no cover - 环境未装依赖时给出明确提示
    raise ImportError("缺少 yt-dlp，请先 `pip install yt-dlp`") from exc


# 语言优先级：越靠前越优先。前缀匹配，覆盖 zh-Hans / zh-CN / en-US 等变体。
LANG_PRIORITY = ("zh-Hans", "zh-Hant", "zh", "en")

# 常见平台域名 -> 平台名
_PLATFORM_PATTERNS = {
    "bilibili": re.compile(r"(bilibili\.com|b23\.tv)", re.I),
    "youtube": re.compile(r"(youtube\.com|youtu\.be)", re.I),
}


class FetchError(RuntimeError):
    """抓取过程中的可预期错误（网络、无字幕、URL 非法等）。"""


@dataclass
class SubtitleTrack:
    """一条可下载的字幕轨。"""

    lang: str
    url: str
    ext: str
    auto: bool  # 是否为自动生成字幕


@dataclass
class VideoInfo:
    """视频元数据与已解析的字幕文本。"""

    platform: str
    video_id: str
    title: str
    uploader: str
    duration: int  # 秒
    webpage_url: str
    transcript: str = ""
    transcript_lang: str = ""
    transcript_is_auto: bool = False
    description: str = ""
    subtitle_tracks: list[SubtitleTrack] = field(default_factory=list)

    @property
    def duration_str(self) -> str:
        if not self.duration:
            return "未知"
        m, s = divmod(int(self.duration), 60)
        h, m = divmod(m, 60)
        return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:d}:{s:02d}"


def detect_platform(url: str) -> str:
    """从 URL 判断平台，返回 'bilibili' / 'youtube' / 'unknown'。"""
    for name, pat in _PLATFORM_PATTERNS.items():
        if pat.search(url):
            return name
    return "unknown"


def _pick_best_track(
    subtitles: dict, auto_captions: dict
) -> Optional[SubtitleTrack]:
    """按语言与人工/自动优先级挑选最佳字幕轨。"""

    def find_in(source: dict, auto: bool) -> Optional[SubtitleTrack]:
        for want in LANG_PRIORITY:
            for lang, formats in source.items():
                if not lang.startswith(want):
                    continue
                # 优先取带时间轴的可解析格式，退而取任意
                chosen = None
                for fmt in formats:
                    ext = fmt.get("ext", "")
                    if ext in ("json3", "srv3", "vtt", "srt", "ttml"):
                        chosen = fmt
                        if ext in ("json3", "vtt", "srt"):
                            break
                chosen = chosen or (formats[-1] if formats else None)
                if chosen and chosen.get("url"):
                    return SubtitleTrack(
                        lang=lang,
                        url=chosen["url"],
                        ext=chosen.get("ext", ""),
                        auto=auto,
                    )
        return None

    # 人工字幕优先，其次自动字幕
    return find_in(subtitles or {}, auto=False) or find_in(
        auto_captions or {}, auto=True
    )


def _parse_subtitle(text: str, ext: str) -> str:
    """把字幕原文解析为去重后的纯文本。支持 vtt / srt / json3。"""
    ext = ext.lower()
    if ext == "json3":
        return _parse_json3(text)
    if ext in ("vtt", "srt", "srv3", "ttml"):
        return _parse_timed_text(text)
    # 未知格式：粗暴清洗
    return _dedup_lines(re.split(r"[\r\n]+", text))


def _parse_json3(text: str) -> str:
    import json

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text.strip()
    lines: list[str] = []
    for event in data.get("events", []):
        segs = event.get("segs") or []
        line = "".join(seg.get("utf8", "") for seg in segs).strip()
        if line:
            lines.append(line)
    return _dedup_lines(lines)


def _parse_timed_text(text: str) -> str:
    """解析 vtt / srt / ttml：剥离时间戳与标签，保留文本。"""
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        # 跳过 vtt 头、序号、时间轴
        if line.upper().startswith("WEBVTT") or line.startswith("NOTE"):
            continue
        if line.isdigit():
            continue
        if "-->" in line:
            continue
        # 去 ttml/vtt 内联标签
        line = re.sub(r"<[^>]+>", "", line)
        line = re.sub(r"\{\\?[^}]*\}", "", line)  # srt 样式标记
        line = line.strip()
        if line:
            lines.append(line)
    return _dedup_lines(lines)


def _dedup_lines(lines: list[str]) -> str:
    """合并相邻重复行（自动字幕常见的滚动重复）。"""
    out: list[str] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if out and out[-1] == line:
            continue
        out.append(line)
    return "\n".join(out)


def _cookie_opts(
    cookies_from_browser: Optional[str], cookies_file: Optional[str]
) -> dict:
    """把 cookie 来源转成 yt-dlp 选项。cookies.txt 文件优先，其次浏览器。"""
    opts: dict = {}
    if cookies_file:
        opts["cookiefile"] = cookies_file
    elif cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    return opts


def fetch_video(
    url: str,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
) -> VideoInfo:
    """
    抓取视频元数据与字幕文本。

    :param url: 视频链接（B站或 YouTube）
    :param cookies_from_browser: 可选，从浏览器读取 cookie 的名字
        （如 'chrome' / 'edge'），用于需要登录才可见的字幕（B站 AI 字幕等）。
    :param cookies_file: 可选，Netscape 格式 cookies.txt 路径，比读浏览器更稳。
    :raises FetchError: 网络失败、URL 非法或无可用字幕。
    """
    platform = detect_platform(url)
    if platform == "unknown":
        raise FetchError(f"暂不支持的链接：{url}（目前支持 Bilibili、YouTube）")

    cookie_opts = _cookie_opts(cookies_from_browser, cookies_file)
    base_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "http_headers": _HTTP_HEADERS,
        **cookie_opts,
    }

    try:
        with YoutubeDL(base_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:  # yt-dlp 抛的异常类型繁杂，统一归一
        # B站新版风控常让 yt-dlp 抓网页就 412 失败；此时回退到官方 API 直连。
        if platform == "bilibili":
            fallback = _bilibili_full_fallback(url, cookies_file, exc)
            if fallback is not None:
                return fallback
        raise FetchError(f"yt-dlp 提取失败：{exc}") from exc

    if info is None:
        raise FetchError("yt-dlp 未返回任何信息")

    # 播放列表只取第一个条目
    if info.get("_type") == "playlist" and info.get("entries"):
        info = info["entries"][0]

    video = VideoInfo(
        platform=platform,
        video_id=str(info.get("id", "")),
        title=info.get("title", "未知标题"),
        uploader=info.get("uploader") or info.get("channel") or "未知作者",
        duration=int(info.get("duration") or 0),
        webpage_url=info.get("webpage_url", url),
        description=(info.get("description") or "")[:2000],
    )

    track = _pick_best_track(
        info.get("subtitles") or {}, info.get("automatic_captions") or {}
    )
    if track is None:
        # B站：yt-dlp 抓不到 AI 字幕，改走 B站接口直连（需要 SESSDATA）。
        if platform == "bilibili":
            _try_bilibili_direct(video, url, cookies_file)
        return video  # 仍无则交给上层决定是否回退

    video.subtitle_tracks.append(track)

    # 先试 yt-dlp 自身下载（HTTP 栈更稳，能扛住 YouTube 的 429），
    # 失败再退回裸 requests。
    text, ext = _download_via_ytdlp(url, track.lang, track.auto, cookie_opts)
    if text is None:
        text = _download_subtitle(track.url)
        ext = track.ext
    if text is None:
        return video  # 交给上层回退

    video.transcript = _parse_subtitle(text, ext)
    video.transcript_lang = track.lang
    video.transcript_is_auto = track.auto
    return video


def _bilibili_full_fallback(
    url: str, cookies_file: Optional[str], ydl_exc: Exception
) -> Optional[VideoInfo]:
    """yt-dlp 抓 B站失败时，用官方 API 直连补齐元数据 + 字幕。失败返回 None。"""
    from . import bilibili

    print(f"[warn] yt-dlp 抓 B站失败（{ydl_exc}），改用官方 API 直连 …")
    sessdata = (
        bilibili.sessdata_from_cookiefile(cookies_file) if cookies_file else None
    )
    try:
        title, uploader, duration, text, lang, is_auto = (
            bilibili.fetch_bilibili_full(url, sessdata)
        )
    except Exception as exc:
        print(f"[warn] B站官方 API 直连也失败：{exc}")
        return None

    bvid = bilibili.extract_bvid(url) or ""
    return VideoInfo(
        platform="bilibili",
        video_id=bvid,
        title=title,
        uploader=uploader,
        duration=duration,
        webpage_url=url,
        transcript=text,
        transcript_lang=lang,
        transcript_is_auto=is_auto,
    )


def _try_bilibili_direct(
    video: VideoInfo, url: str, cookies_file: Optional[str]
) -> None:
    """用 B站接口直连抓 AI 字幕，成功则写入 video；失败静默（打印告警）。"""
    from . import bilibili

    sessdata = None
    if cookies_file:
        sessdata = bilibili.sessdata_from_cookiefile(cookies_file)
    try:
        text, lang, is_auto = bilibili.fetch_bilibili_subtitle(url, sessdata)
    except Exception as exc:
        print(f"[warn] B站字幕直连失败：{exc}")
        return
    video.transcript = text  # B站接口返回已是分行纯文本
    video.transcript_lang = lang
    video.transcript_is_auto = is_auto


def _download_via_ytdlp(
    url: str, lang: str, auto: bool, cookie_opts: dict
) -> tuple[Optional[str], str]:
    """
    用 yt-dlp 把字幕下到临时目录再读回。返回 (文本, 扩展名)；失败返回 (None, "")。

    yt-dlp 会带上完整的会话/头/重试逻辑，比裸 requests 更能扛 YouTube 429。
    """
    import glob
    import tempfile

    with tempfile.TemporaryDirectory(prefix="vsub_") as tmp:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "writesubtitles": not auto,
            "writeautomaticsub": auto,
            "subtitleslangs": [lang],
            "subtitlesformat": "json3/vtt/srt/best",
            "http_headers": _HTTP_HEADERS,
            "sleep_interval_subtitles": 1,
            "retries": 5,
            "outtmpl": {"default": tmp + "/%(id)s.%(ext)s"},
            **cookie_opts,
        }
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([url])
        except Exception as exc:
            print(f"[warn] yt-dlp 字幕下载失败：{exc}")
            return None, ""

        # 找出下载到的字幕文件，按可解析格式优先级挑选
        for pref in ("json3", "vtt", "srt", "srv3", "ttml"):
            hits = glob.glob(f"{tmp}/*.{pref}")
            if hits:
                try:
                    with open(hits[0], "r", encoding="utf-8") as f:
                        return f.read(), pref
                except OSError:
                    continue
        # 兜底：任何字幕文件
        any_hits = [
            p
            for p in glob.glob(f"{tmp}/*")
            if p.rsplit(".", 1)[-1] not in ("json", "info")
        ]
        if any_hits:
            ext = any_hits[0].rsplit(".", 1)[-1]
            try:
                with open(any_hits[0], "r", encoding="utf-8") as f:
                    return f.read(), ext
            except OSError:
                pass
    return None, ""


def _download_subtitle(url: str, retries: int = 3) -> Optional[str]:
    """裸 requests 下载字幕，带 UA 头与针对 429 的退避重试；失败返回 None。"""
    last_exc: Optional[Exception] = None
    for attempt in range(retries):
        try:
            resp = requests.get(url, headers=_HTTP_HEADERS, timeout=30)
            if resp.status_code == 429:
                time.sleep(2 * (attempt + 1))  # 线性退避
                continue
            resp.raise_for_status()
            resp.encoding = resp.apparent_encoding or "utf-8"
            return resp.text
        except requests.RequestException as exc:
            last_exc = exc
            time.sleep(1.5 * (attempt + 1))
    if last_exc:
        print(f"[warn] 字幕下载失败，将尝试回退：{last_exc}")
    return None
