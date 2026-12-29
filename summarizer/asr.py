#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
语音识别(ASR)兜底模块：无字幕视频时，下载音频并用 faster-whisper 转写。

何时用：fetcher 走完 yt-dlp 与 B站接口直连仍拿不到任何字幕轨时，
由上层(main)调用本模块，下载音频流转写成文字，再交给摘要。

设计取舍：
- 只下音频流(bestaudio)，不下整段视频，省流量、省时间。
- faster-whisper 内部用 PyAV(av) 解码音频，不依赖系统安装的 ffmpeg。
- 模型按需下载并缓存到本地(默认 HuggingFace 缓存)；首次会较慢。
- 全程本地推理，音频与文本不外发。
"""

from __future__ import annotations

import glob
import hashlib
import os
import re
import tempfile
from typing import Optional

import requests

_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


class ASRError(RuntimeError):
    """ASR 过程中的可预期错误（下载失败、依赖缺失、转写失败等）。"""


_CACHE_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "output", ".asr_cache"
)


def _cache_path(url: str) -> str:
    """由视频链接推导稳定缓存文件名（同视频不同追踪参数命中同一缓存，B站分P ?p=N 区分缓存）。"""
    m = (
        re.search(r"(BV[0-9A-Za-z]+|av\d+)", url)
        or re.search(r"[?&]v=([\w-]{11})", url)
        or re.search(r"youtu\.be/([\w-]{11})", url)
    )
    vid = m.group(1) if m else hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    mp = re.search(r"[?&]p=(\d+)", url, re.I)
    if mp and int(mp.group(1)) > 1:
        vid = f"{vid}_p{int(mp.group(1))}"
    return os.path.join(_CACHE_DIR, f"{vid}.txt")


def _download_audio(
    url: str,
    tmpdir: str,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    on_log=None,
) -> str:
    """用 yt-dlp 下载 bestaudio 到 tmpdir，返回音频文件路径。"""
    try:
        from yt_dlp import YoutubeDL
    except ImportError as exc:  # pragma: no cover
        raise ASRError("缺少 yt-dlp，无法下载音频") from exc

    cookie_opts: dict = {}
    if cookies_file:
        cookie_opts["cookiefile"] = cookies_file
    elif cookies_from_browser:
        cookie_opts["cookiesfrombrowser"] = (cookies_from_browser,)

    opts = {
        "quiet": True,
        "no_warnings": True,
        # 只要音频；不做后处理转码(避免依赖系统 ffmpeg)，原封下载
        "format": "bestaudio/best",
        "http_headers": _HTTP_HEADERS,
        "retries": 5,
        "outtmpl": {"default": os.path.join(tmpdir, "%(id)s.%(ext)s")},
        **cookie_opts,
    }
    try:
        with YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as exc:
        raise ASRError(f"音频下载失败：{exc}") from exc

    files = [
        p
        for p in glob.glob(os.path.join(tmpdir, "*"))
        if not p.endswith((".part", ".ytdl"))
    ]
    if not files:
        raise ASRError("未下载到音频文件")
    # 取体积最大的那个（音频主体）
    files.sort(key=lambda p: os.path.getsize(p), reverse=True)
    return files[0]


def _is_bilibili_url(url: str) -> bool:
    return bool(re.search(r"(bilibili\.com|b23\.tv)", url, re.I))


def _download_audio_bili_html5(
    url: str, tmpdir: str, on_log=None
) -> str:
    """B站专用兜底：走 platform=html5 的 durl 直链下载渐进式 MP4。

    未登录时 B站 playurl 的 DASH 流全量分配到 PCDN 节点
    （xy<ip>xy.mcdn.bilivideo.cn:8082），这些节点常拒连/DNS 失效，yt-dlp
    必挂；且 upsig 签名绑定 os=mcdn 与路径，换 Host 到正规镜像一律 403。
    html5 通道免登录、返回音画合一的 mp4（落在 mirrorbd 等正规 upos 镜像），
    faster-whisper 的 PyAV 只取音轨即可，画质无所谓。
    """
    from . import bilibili

    def log(msg: str) -> None:
        if on_log:
            on_log(msg)

    segs = bilibili.fetch_bilibili_audio_durl(url)
    out = os.path.join(tmpdir, "bili_html5.mp4")
    total = sum(size for _, size in segs) or 0
    log(
        f"html5 直链共 {len(segs)} 段 / 约 {total / 1048576:.1f} MB，开始下载 …"
    )
    done_total = 0
    with open(out, "wb") as f:
        for i, (u, _size) in enumerate(segs, 1):
            resp = requests.get(
                u,
                headers={**_HTTP_HEADERS, "Referer": "https://www.bilibili.com"},
                stream=True,
                timeout=(15, 120),
            )
            resp.raise_for_status()
            last_report = done_total
            for chunk in resp.iter_content(chunk_size=512 * 1024):
                if not chunk:
                    continue
                f.write(chunk)
                done_total += len(chunk)
                if on_log and done_total - last_report >= 8 * 1048576:
                    last_report = done_total
                    pct = done_total / total * 100 if total else 0
                    log(
                        f"  已下载 {done_total / 1048576:.1f}"
                        f"/{total / 1048576:.1f} MB（{pct:.0f}%）"
                    )
    if os.path.getsize(out) == 0:
        raise ASRError("html5 直链下载为空")
    return out


def transcribe_url(
    url: str,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    model_size: str = "small",
    language: Optional[str] = None,
    on_log=None,
) -> tuple[str, str]:
    """
    下载视频音频并转写为文字。

    :param model_size: faster-whisper 模型规格 tiny/base/small/medium/large-v3。
        中文股评口播用 small 通常够用；要更准可上 medium（更慢、更占内存）。
    :param language: 强制识别语言（如 'zh'）。None 则自动检测。
    :return: (转写全文, 识别语言标记)
    :raises ASRError: 依赖缺失、下载或转写失败。
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:  # pragma: no cover
        raise ASRError(
            "缺少 faster-whisper，请先 `pip install faster-whisper`"
        ) from exc

    def log(msg: str) -> None:
        if on_log:
            on_log(msg)

    # 缓存：转写很耗时，同视频重跑时直接复用已转写文本。
    cache_path = _cache_path(url)
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = f.read().strip()
            if cached:
                log("命中 ASR 缓存，跳过转写 …")
                return cached, "zh"
        except OSError:
            pass

    with tempfile.TemporaryDirectory(prefix="vasr_") as tmp:
        log("下载音频流 …")
        if _is_bilibili_url(url):
            # B站优先走 html5 直链（免登录、正规 CDN）：yt-dlp 的 DASH 流
            # 未登录时全量落在 PCDN 死节点上，先试纯属浪费时间。
            try:
                audio_path = _download_audio_bili_html5(url, tmp, on_log)
            except Exception as exc:
                log(f"html5 直链下载失败（{exc}），回退 yt-dlp 音频流 …")
                audio_path = _download_audio(
                    url, tmp, cookies_from_browser, cookies_file, on_log
                )
        else:
            audio_path = _download_audio(
                url, tmp, cookies_from_browser, cookies_file, on_log
            )
        size_mb = os.path.getsize(audio_path) / 1024 / 1024
        log(f"音频已下载（{size_mb:.1f} MB），加载 whisper 模型 [{model_size}] …")

        # CPU int8：无 GPU 也能跑，内存占用低
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        log("开始转写（首次运行会下载模型，请耐心等待）…")
        segments, info = model.transcribe(
            audio_path,
            language=language,
            vad_filter=True,  # 过滤静音，减少幻听
            beam_size=5,
        )

        parts: list[str] = []
        for seg in segments:
            t = seg.text.strip()
            if t:
                parts.append(t)
        text = "\n".join(parts)

    if not text.strip():
        raise ASRError("转写结果为空（音频可能无语音或全程静音）")

    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass  # 缓存写失败不影响主流程

    lang = getattr(info, "language", None) or language or "unknown"
    return text, lang
