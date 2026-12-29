#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""联网冒烟测试：只验证字幕抓取，不调用 Claude。手动运行。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from summarizer.fetcher import fetch_video

url = sys.argv[1] if len(sys.argv) > 1 else "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
print(f"抓取：{url}")
v = fetch_video(url)
print(f"平台   : {v.platform}")
print(f"标题   : {v.title}")
print(f"作者   : {v.uploader}")
print(f"时长   : {v.duration_str}")
print(f"字幕语言: {v.transcript_lang} (auto={v.transcript_is_auto})")
print(f"字幕字数: {len(v.transcript)}")
print("--- 前 300 字 ---")
print(v.transcript[:300])
