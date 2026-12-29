#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
摘要模块：把字幕文本交给 DeepSeek，生成结构化的核心观点摘要。

- 走 DeepSeek 的 OpenAI 兼容接口（openai SDK + base_url）。
- 模型默认 deepseek-v4-pro，可通过环境变量或参数切换（如 deepseek-v4-flash）。
- 超长字幕做字符级截断，避免超出上下文窗口；截断时在提示中说明。
- 输出为中文 Markdown，含一句话概述、核心观点列表、关键论据与结论。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

try:
    from openai import OpenAI
except ImportError as exc:  # pragma: no cover
    raise ImportError("缺少 openai，请先 `pip install openai`") from exc


DEFAULT_MODEL = "deepseek-v4-pro"
DEFAULT_BASE_URL = "https://api.deepseek.com"
# 字幕字符上限：保守取值，超出则截断。DeepSeek 上下文约 64K token，
# 这里以字符粗控（中文约 1 字符≈1 token），留足余量给提示与输出。
MAX_TRANSCRIPT_CHARS = 45_000

# ==================== 通用模式 ====================
SYSTEM_PROMPT = """你是一名严谨的内容分析助手。用户会给你一段视频的字幕文本，\
你的任务是提炼视频的核心观点，而不是逐字复述。要求：

1. 只依据字幕内容归纳，不臆造字幕中没有的信息；字幕若含明显识别错误，可据上下文合理修正。
2. 区分"事实陈述"与"作者观点/主张"，摘要以核心观点为主。
3. 语言精炼、结构清晰，使用中文。
4. 严格按下面的 Markdown 模板输出，不要添加额外前后缀。"""

USER_TEMPLATE = """视频标题：{title}
作者/UP主：{uploader}
时长：{duration}
平台：{platform}
字幕语言：{lang}{auto_note}{trunc_note}

以下是视频字幕文本：
<transcript>
{transcript}
</transcript>

请按以下模板输出摘要：

## 一句话概述
（用一句话概括整个视频在讲什么）

## 核心观点
1. （观点一，加粗关键词）
2. （观点二）
3. （……按重要性排序，通常 3–7 条）

## 关键论据与例子
- （支撑上述观点的主要数据、案例或推理）

## 结论 / 作者立场
（视频最终想传达的结论或态度；若无明确结论则说明）

## 备注
（可选：字幕质量、明显缺漏或需谨慎看待之处；无则写"无"）"""

# ==================== 股评模式 ====================
# 股评类视频重点提炼作者的"下一步计划和策略"，弱化其感慨、吐槽、情绪表达。
STOCK_SYSTEM_PROMPT = """你是一名专业的投研笔记整理助手。用户会给你一段股评/盘面\
复盘类视频的字幕文本。你的核心任务是提炼作者【下一步的操作计划与交易策略】，\
而不是复述他的感慨、吐槽和情绪化表达。要求：

1. 重点抓：看多/看空的具体品种或板块、计划买入或卖出的方向、仓位与择时条件（在什么价位/\
信号下进出）、止盈止损与风控纪律、需要重点观察的信号。
2. 明确区分【事实/行情描述】与【作者的主观判断和计划】，输出以后者为主。
3. 对作者的情绪宣泄、口头禅、无信息量的感叹一律忽略，不要写进摘要。
4. 涉及具体点位、指标、时间节点时尽量保留，但注明这些是作者观点、非事实。
5. 语言精炼、结构清晰、可执行，使用中文。
6. 严格按下面的 Markdown 模板输出，不要添加额外前后缀。
7. 必须在结尾风险提示中说明：以上为作者个人观点，不构成投资建议。"""

STOCK_USER_TEMPLATE = """视频标题：{title}
作者/UP主：{uploader}
时长：{duration}
平台：{platform}
字幕语言：{lang}{auto_note}{trunc_note}

以下是股评视频字幕文本：
<transcript>
{transcript}
</transcript>

请按以下模板输出摘要（聚焦"下一步计划与策略"，忽略情绪化内容）：

## 一句话结论
（作者对当前市场的总体判断 + 下一步主要打算，一句话）

## 下一步操作计划
- **看多/计划买入**：（品种/板块 + 进场条件/价位/信号；无则写"无"）
- **看空/计划卖出/回避**：（品种/板块 + 理由/离场条件；无则写"无"）
- **持有/观望**：（暂不动手、等待信号的品种 + 等待的具体条件）

## 择时与仓位策略
（作者提到的进出场时机、仓位管理、加减仓节奏、止盈止损纪律等；无则写"无"）

## 重点观察信号
- （作者强调下一步要盯的关键点位、指标、事件或时间节点）

## 对各板块/品种的具体判断
| 品种/板块 | 方向 | 关键理由/条件 |
|-----------|------|---------------|
| （逐项列出作者点评过的品种，方向填 看多/看空/观望） | | |

## 风险提示
（字幕质量说明 + 必写：以上均为作者个人观点，不构成投资建议）"""

# 股评类关键词，用于 mode='auto' 时自动识别
_STOCK_KEYWORDS = (
    "复盘", "个股", "板块", "仓位", "止盈", "止损", "减仓", "加仓", "抄底",
    "反弹", "破位", "涨停", "跌停", "大盘", "指数", "A股", "港股", "美股",
    "均线", "支撑", "压力", "K线", "看多", "看空", "行情", "主力", "ETF",
    "创业板", "科创", "沪深", "上证", "牛市", "熊市", "回踩", "建仓",
)


@dataclass
class SummaryResult:
    text: str
    model: str
    input_chars: int
    truncated: bool
    mode: str = "general"


def detect_mode(title: str, transcript: str) -> str:
    """根据标题+字幕里的股评关键词命中数，判断是否为股评类。返回 'stock' / 'general'。"""
    sample = (title + "\n" + transcript[:3000])
    hits = sum(1 for kw in _STOCK_KEYWORDS if kw in sample)
    return "stock" if hits >= 4 else "general"


def _build_user_prompt(
    *, title, uploader, duration, platform, lang, is_auto, transcript, mode="general"
) -> tuple[str, bool]:
    truncated = len(transcript) > MAX_TRANSCRIPT_CHARS
    if truncated:
        transcript = transcript[:MAX_TRANSCRIPT_CHARS]
    auto_note = "（自动生成，可能有识别误差）" if is_auto else ""
    trunc_note = (
        "\n注意：字幕过长已截断，仅提供前一部分。" if truncated else ""
    )
    template = STOCK_USER_TEMPLATE if mode == "stock" else USER_TEMPLATE
    prompt = template.format(
        title=title,
        uploader=uploader,
        duration=duration,
        platform=platform,
        lang=lang or "未知",
        auto_note=auto_note,
        trunc_note=trunc_note,
        transcript=transcript,
    )
    return prompt, truncated


def summarize_transcript(
    *,
    transcript: str,
    title: str = "",
    uploader: str = "",
    duration: str = "",
    platform: str = "",
    lang: str = "",
    is_auto: bool = False,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    max_tokens: int = 16000,
    mode: str = "auto",
) -> SummaryResult:
    """
    调用 DeepSeek 生成摘要。api_key 缺省时从 DEEPSEEK_API_KEY 读取。

    :param base_url: DeepSeek 接口地址，缺省从 DEEPSEEK_BASE_URL 读，
        再缺省用 https://api.deepseek.com。
    :param mode: 摘要模式。
        'general' 通用观点摘要；
        'stock'   股评模式，聚焦作者的下一步计划与交易策略；
        'auto'    根据标题/字幕关键词自动判断（默认）。
    """
    if not transcript.strip():
        raise ValueError("字幕文本为空，无法摘要")

    key = api_key or os.getenv("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError(
            "未找到 DEEPSEEK_API_KEY，请在 .env 或环境变量中配置"
        )

    if mode == "auto":
        mode = detect_mode(title, transcript)

    model = model or os.getenv("SUMMARIZER_MODEL") or DEFAULT_MODEL
    base = base_url or os.getenv("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL
    client = OpenAI(api_key=key, base_url=base)

    user_prompt, truncated = _build_user_prompt(
        title=title,
        uploader=uploader,
        duration=duration,
        platform=platform,
        lang=lang,
        is_auto=is_auto,
        transcript=transcript,
        mode=mode,
    )
    system = STOCK_SYSTEM_PROMPT if mode == "stock" else SYSTEM_PROMPT

    # 偶发情况下 DeepSeek 会返回空 content（接口抖动或 reasoning 占满），
    # 这里做简单重试，避免把空摘要静默写盘。
    text = ""
    last_err: Exception | None = None
    for attempt in range(1, 4):
        resp = client.chat.completions.create(
            model=model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt},
            ],
        )
        text = (resp.choices[0].message.content or "").strip()
        if text:
            break
        last_err = RuntimeError(f"第 {attempt} 次调用返回空内容")
        if attempt < 3:
            time.sleep(attempt * 2)

    if not text:
        raise RuntimeError("摘要接口连续 3 次返回空内容，请稍后重试") from last_err

    return SummaryResult(
        text=text,
        model=model,
        input_chars=len(transcript),
        truncated=truncated,
        mode=mode,
    )
