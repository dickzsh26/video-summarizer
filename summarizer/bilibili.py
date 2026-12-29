#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
B站 AI 字幕直连接口。

yt-dlp 目前抓不到 B站的 AI 生成字幕（ai-zh 等），但 B站的播放器接口
`x/player/wbi/v2` 会返回字幕清单与 JSON 字幕地址。本模块登录态下直接调它，
作为 fetcher 里 yt-dlp 抓不到字幕时的 B站兜底。

需要登录态：字幕接口要求带上 SESSDATA cookie，否则返回空清单。
SESSDATA 从 cookies.txt（Netscape 格式）或浏览器 cookie 中取。
"""

from __future__ import annotations

import re
from typing import Optional

import requests

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com",
}

_BV_RE = re.compile(r"(BV[0-9A-Za-z]{10})")
_PAGE_RE = re.compile(r"[?&]p=(\d+)", re.I)

# B站 AI 字幕语言优先级（接口返回的 lan 字段）
_BILI_LANG_PRIORITY = ("zh-Hans", "zh-CN", "ai-zh", "zh", "ai-en", "en")


def extract_bvid(url: str) -> Optional[str]:
    m = _BV_RE.search(url)
    return m.group(1) if m else None


def extract_page_num(url: str) -> int:
    """从 B站 URL 解析分P号 ?p=N（默认 1）。"""
    m = _PAGE_RE.search(url)
    if not m:
        return 1
    p = int(m.group(1))
    return p if p >= 1 else 1


def _resolve_page_info(data: dict, page_num: int) -> tuple[Optional[int], str, int]:
    """根据分P号从 view data 提取 (cid, 标题, 时长秒)。"""
    title = data.get("title", "未知标题")
    pages = data.get("pages") or []
    if pages and 1 <= page_num <= len(pages):
        pg = pages[page_num - 1]
        cid = pg.get("cid") or data.get("cid")
        part = (pg.get("part") or "").strip()
        dur = int(pg.get("duration") or data.get("duration") or 0)
        if len(pages) > 1 and part:
            title = f"{title} [P{page_num} {part}]"
        return cid, title, dur
    return data.get("cid"), title, int(data.get("duration") or 0)


def sessdata_from_cookiefile(path: str) -> Optional[str]:
    """从 Netscape 格式 cookies.txt 里取 SESSDATA。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("#") or "\t" not in line:
                    continue
                parts = line.rstrip("\n").split("\t")
                # Netscape: domain flag path secure expiry name value
                if len(parts) >= 7 and parts[5] == "SESSDATA":
                    return parts[6]
    except OSError:
        return None
    return None


def _pick_lang(subtitles: list[dict]) -> Optional[dict]:
    """按优先级挑一条字幕。subtitles 为接口返回的 subtitle.subtitles 列表。"""
    for want in _BILI_LANG_PRIORITY:
        for s in subtitles:
            lan = s.get("lan", "")
            if lan == want or lan.startswith(want):
                if s.get("subtitle_url"):
                    return s
    # 实在没匹配到语言，就取第一条带 url 的
    for s in subtitles:
        if s.get("subtitle_url"):
            return s
    return None


def fetch_bilibili_subtitle(
    url: str, sessdata: Optional[str]
) -> tuple[str, str, bool]:
    """
    直连 B站接口抓字幕。

    :return: (纯文本, 语言标记, 是否自动生成)
    :raises RuntimeError: 无 BV 号、接口报错或无字幕。
    """
    _, _, _, text, lang, is_auto = fetch_bilibili_full(url, sessdata)
    return text, lang, is_auto


def fetch_bilibili_full(
    url: str, sessdata: Optional[str]
) -> tuple[str, str, int, str, str, bool]:
    """
    直连 B站接口抓元数据 + 字幕，作为 yt-dlp 抓不到（如 412 风控）时的兜底。

    :return: (标题, UP主, 时长秒, 字幕纯文本, 语言标记, 是否自动生成)
    :raises RuntimeError: 无 BV 号、接口报错或无字幕。
    """
    bvid = extract_bvid(url)
    if not bvid:
        raise RuntimeError("无法从链接解析 BV 号")

    cookies = {"SESSDATA": sessdata} if sessdata else {}

    # 1. 拿 aid / cid 与元数据
    view = requests.get(
        "https://api.bilibili.com/x/web-interface/view",
        params={"bvid": bvid},
        headers=_HEADERS,
        cookies=cookies,
        timeout=20,
    ).json()
    if view.get("code") != 0:
        raise RuntimeError(f"view 接口错误：{view.get('message')}")
    data = view.get("data", {})
    aid = data.get("aid")
    cid, title, duration = _resolve_page_info(data, extract_page_num(url))
    if not (aid and cid):
        raise RuntimeError("未取到 aid/cid")

    uploader = (data.get("owner") or {}).get("name", "未知作者")

    # 2. 拿字幕清单
    player = requests.get(
        "https://api.bilibili.com/x/player/wbi/v2",
        params={"aid": aid, "cid": cid},
        headers=_HEADERS,
        cookies=cookies,
        timeout=20,
    ).json()
    if player.get("code") != 0:
        raise RuntimeError(f"player 接口错误：{player.get('message')}")

    subs = player.get("data", {}).get("subtitle", {}).get("subtitles", [])
    if not subs:
        hint = "" if sessdata else "（未提供 SESSDATA，登录态字幕不可见）"
        raise RuntimeError(f"该视频无可用字幕{hint}")

    chosen = _pick_lang(subs)
    if not chosen:
        raise RuntimeError("字幕清单里没有可下载的地址")

    sub_url = chosen["subtitle_url"]
    if sub_url.startswith("//"):
        sub_url = "https:" + sub_url

    # 3. 下载并解析 JSON 字幕（B站字幕为 {body:[{content:..},..]} 结构）
    sj = requests.get(sub_url, headers=_HEADERS, timeout=30).json()
    lines = [
        b.get("content", "").strip()
        for b in sj.get("body", [])
        if b.get("content", "").strip()
    ]
    if not lines:
        raise RuntimeError("字幕内容为空")

    lang = chosen.get("lan", "")
    is_auto = lang.startswith("ai-")
    return title, uploader, duration, "\n".join(lines), lang, is_auto


def fetch_bilibili_audio_durl(url: str) -> list[tuple[str, int]]:
    """免登录走 platform=html5 的 playurl 拿 durl 渐进式 MP4 直链。

    背景：未登录时 playurl 的 DASH 音视频流全量落在 PCDN 节点
    （xy<ip>xy.mcdn.bilivideo.cn:8082，域名编码节点 IP），这些节点经常
    拒连/DNS 失效；而 html5 通道返回的 durl 直链落在正规 upos 镜像
    （mirrorbd/mirrorcoso1 等），可稳定直下。且 DASH URL 的 upsig 签名
    绑定 os=mcdn 与完整路径，改写到镜像站一律 403，无法换 Host 修复。

    :return: [(下载 URL, 预期字节数), ...]（多段时按序拼接下载）
    :raises RuntimeError: 无 BV 号、接口报错或无 durl。
    """
    bvid = extract_bvid(url)
    if not bvid:
        raise RuntimeError("无法从链接解析 BV 号")

    view = requests.get(
        "https://api.bilibili.com/x/web-interface/view",
        params={"bvid": bvid},
        headers=_HEADERS,
        timeout=20,
    ).json()
    if view.get("code") != 0:
        raise RuntimeError(f"view 接口错误：{view.get('message')}")
    data = view.get("data") or {}
    cid, _, _ = _resolve_page_info(data, extract_page_num(url))
    if not cid:
        raise RuntimeError("未取到 cid")

    play = requests.get(
        "https://api.bilibili.com/x/player/playurl",
        params={
            "bvid": bvid,
            "cid": cid,
            "platform": "html5",
            "high_quality": 1,
            "qn": 16,
        },
        headers=_HEADERS,
        timeout=20,
    ).json()
    if play.get("code") != 0:
        raise RuntimeError(f"playurl 接口错误：{play.get('message')}")
    durl = (play.get("data") or {}).get("durl") or []
    if not durl:
        raise RuntimeError("html5 playurl 未返回 durl 直链")
    return [(d["url"], int(d.get("size") or 0)) for d in durl]
