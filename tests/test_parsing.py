#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""字幕解析与平台识别的单元测试（不联网）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from summarizer.fetcher import (
    _dedup_lines,
    _parse_json3,
    _parse_subtitle,
    detect_platform,
)
from summarizer.bilibili import _pick_lang, _resolve_page_info, extract_bvid, extract_page_num
from summarizer.asr import _cache_path


def test_detect_platform():
    assert detect_platform("https://www.bilibili.com/video/BV1xx") == "bilibili"
    assert detect_platform("https://b23.tv/abcd") == "bilibili"
    assert detect_platform("https://youtu.be/dQw4w9WgXcQ") == "youtube"
    assert detect_platform("https://www.youtube.com/watch?v=x") == "youtube"
    assert detect_platform("https://example.com/v") == "unknown"


def test_dedup_lines():
    # 空行被跳过，因此空行两侧的相同文本会被视为相邻并合并
    assert _dedup_lines(["你好", "你好", "世界", "", "世界"]) == "你好\n世界"
    # 中间隔着不同文本则都保留
    assert _dedup_lines(["A", "B", "A"]) == "A\nB\nA"


def test_parse_vtt():
    vtt = """WEBVTT

1
00:00:00.000 --> 00:00:02.000
第一句话

2
00:00:02.000 --> 00:00:04.000
<c>第二句话</c>
"""
    out = _parse_subtitle(vtt, "vtt")
    assert "第一句话" in out
    assert "第二句话" in out
    assert "-->" not in out
    assert "<c>" not in out


def test_parse_srt():
    srt = """1
00:00:01,000 --> 00:00:03,000
Hello world

2
00:00:03,000 --> 00:00:05,000
Second line
"""
    out = _parse_subtitle(srt, "srt")
    assert "Hello world" in out
    assert "Second line" in out
    assert "00:00" not in out


def test_extract_bvid():
    assert extract_bvid("https://www.bilibili.com/video/BV1uaNJ6DEE8/") == "BV1uaNJ6DEE8"
    assert extract_bvid("https://b23.tv/BV1uaNJ6DEE8") == "BV1uaNJ6DEE8"
    assert extract_bvid("https://youtu.be/xxxx") is None


def test_bili_multi_page():
    assert extract_page_num("https://www.bilibili.com/video/BV1yK4y1J73b/") == 1
    assert extract_page_num("https://www.bilibili.com/video/BV1yK4y1J73b/?p=3") == 3
    cid, title, dur = _resolve_page_info(
        {"title": "T", "cid": 11, "duration": 100, "pages": [{"cid": 11, "part": "A", "duration": 40}, {"cid": 22, "part": "B", "duration": 60}]},
        2,
    )
    assert cid == 22 and "[P2 B]" in title and dur == 60
    assert _cache_path("https://www.bilibili.com/video/BV1yK4y1J73b/?p=1").endswith("BV1yK4y1J73b.txt")
    assert _cache_path("https://www.bilibili.com/video/BV1yK4y1J73b/?p=3").endswith("BV1yK4y1J73b_p3.txt")


def test_pick_lang_prefers_zh():
    subs = [
        {"lan": "ai-en", "subtitle_url": "//u/en"},
        {"lan": "ai-zh", "subtitle_url": "//u/zh"},
    ]
    # ai-zh 优先级高于 ai-en
    assert _pick_lang(subs)["lan"] == "ai-zh"


def test_pick_lang_skips_no_url():
    subs = [{"lan": "ai-zh", "subtitle_url": ""}, {"lan": "ai-en", "subtitle_url": "//u/en"}]
    assert _pick_lang(subs)["lan"] == "ai-en"


def test_parse_json3():
    data = (
        '{"events":[{"segs":[{"utf8":"你好"},{"utf8":"世界"}]},'
        '{"segs":[{"utf8":"第二段"}]}]}'
    )
    out = _parse_json3(data)
    assert out == "你好世界\n第二段"


if __name__ == "__main__":
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
        except Exception:
            failed += 1
            print(f"FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
