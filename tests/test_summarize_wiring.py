#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""验证摘要提示构建与截断逻辑（不真正调用 API）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from summarizer.summarize import (
    MAX_TRANSCRIPT_CHARS,
    _build_user_prompt,
    detect_mode,
)


def test_detect_mode_stock():
    # 股评类：关键词密集，应判为 stock
    stock_text = "今天A股大跌，创业板破位，半导体设备被杀。仓位要减，止盈止损。"
    assert detect_mode("周五复盘周一展望", stock_text) == "stock"


def test_detect_mode_general():
    # 普通科普：几乎无股评关键词，应判为 general
    general_text = "神经网络的每一层都由若干神经元组成，通过权重连接。"
    assert detect_mode("什么是神经网络", general_text) == "general"


def test_stock_mode_uses_stock_template():
    prompt, _ = _build_user_prompt(
        title="复盘",
        uploader="某UP主",
        duration="10:00",
        platform="bilibili",
        lang="ai-zh",
        is_auto=True,
        transcript="A股复盘，看多半导体。",
        mode="stock",
    )
    assert "下一步操作计划" in prompt
    assert "不构成投资建议" in prompt


def test_prompt_contains_fields():
    prompt, truncated = _build_user_prompt(
        title="测试标题",
        uploader="某UP主",
        duration="10:00",
        platform="bilibili",
        lang="zh",
        is_auto=True,
        transcript="这是一段字幕。",
    )
    assert "测试标题" in prompt
    assert "某UP主" in prompt
    assert "自动生成" in prompt  # is_auto=True 的提示
    assert "这是一段字幕。" in prompt
    assert truncated is False


def test_truncation():
    long_text = "字" * (MAX_TRANSCRIPT_CHARS + 5000)
    prompt, truncated = _build_user_prompt(
        title="t",
        uploader="u",
        duration="1:00",
        platform="youtube",
        lang="en",
        is_auto=False,
        transcript=long_text,
    )
    assert truncated is True
    assert "已截断" in prompt
    # transcript 部分不应超过上限
    assert prompt.count("字") <= MAX_TRANSCRIPT_CHARS + 10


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
