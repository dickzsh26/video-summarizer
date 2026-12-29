#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
视频核心观点摘要工具 —— 命令行入口。

用法：
    conda activate ai_coding
    python main.py <视频链接>
    python main.py <链接> --model deepseek-reasoner --out output/xxx.md
    python main.py <链接> --cookies-file cookies.txt   # B站登录字幕

流程：抓取字幕 -> （必要时回退） -> DeepSeek 摘要 -> 打印并写入 output/。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime

# 支持从项目根目录直接运行
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass  # 没装 dotenv 也能跑，只要环境变量已设

from summarizer.fetcher import FetchError, detect_platform, fetch_video
from summarizer.summarize import summarize_transcript
from summarizer.transcript import fetch_youtube_transcript

OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


def _safe_filename(name: str, limit: int = 60) -> str:
    """把标题清洗成安全的文件名。"""
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip("._ ")
    return (name[:limit] or "video").rstrip("._ ")


def _log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def run(
    url: str,
    model: str | None,
    out: str | None,
    cookies: str | None,
    cookies_file: str | None,
    mode: str = "auto",
    asr: str = "auto",
    asr_model: str = "small",
) -> int:
    platform = detect_platform(url)
    if platform == "unknown":
        _log(f"不支持的链接：{url}")
        _log("目前支持 Bilibili、YouTube。")
        return 2

    _log(f"平台：{platform}，开始抓取字幕 …")
    try:
        video = fetch_video(
            url, cookies_from_browser=cookies, cookies_file=cookies_file
        )
    except FetchError as exc:
        _log(f"抓取失败：{exc}")
        return 1

    # 回退：yt-dlp 没拿到字幕且是 YouTube，试 youtube_transcript_api
    if not video.transcript and platform == "youtube":
        _log("yt-dlp 未取到字幕，尝试 youtube_transcript_api 回退 …")
        try:
            text, lang, is_auto = fetch_youtube_transcript(url)
            video.transcript = text
            video.transcript_lang = lang
            video.transcript_is_auto = is_auto
        except Exception as exc:
            _log(f"回退也失败：{exc}")

    # 回退：仍无字幕时，用 ASR 下载音频转写（asr=off 则跳过）
    if not video.transcript.strip() and asr != "off":
        _log(f"无可用字幕，启用语音识别(ASR) 转写 [模型 {asr_model}] …")
        try:
            from summarizer.asr import transcribe_url

            text, lang = transcribe_url(
                url,
                cookies_from_browser=cookies,
                cookies_file=cookies_file,
                model_size=asr_model,
                on_log=_log,
            )
            video.transcript = text
            video.transcript_lang = f"{lang}·ASR"
            video.transcript_is_auto = True
        except Exception as exc:
            _log(f"ASR 转写失败：{exc}")

    if not video.transcript.strip():
        _log("未能获取到任何字幕文本，无法生成摘要。")
        _log("提示：该视频可能无字幕，且 ASR 转写未成功。")
        return 1

    src = "自动字幕" if video.transcript_is_auto else "人工字幕"
    _log(
        f"已获取字幕（{video.transcript_lang}·{src}，"
        f"{len(video.transcript)} 字），调用 DeepSeek 摘要 …"
    )

    try:
        result = summarize_transcript(
            transcript=video.transcript,
            title=video.title,
            uploader=video.uploader,
            duration=video.duration_str,
            platform=platform,
            lang=video.transcript_lang,
            is_auto=video.transcript_is_auto,
            model=model,
            mode=mode,
        )
    except (RuntimeError, ValueError) as exc:
        _log(f"摘要失败：{exc}")
        return 1

    mode_label = "股评策略" if result.mode == "stock" else "通用观点"
    _log(f"摘要模式：{mode_label}")
    header = (
        f"# {video.title}\n\n"
        f"- 平台：{platform}\n"
        f"- 作者/UP主：{video.uploader}\n"
        f"- 时长：{video.duration_str}\n"
        f"- 链接：{video.webpage_url}\n"
        f"- 字幕：{video.transcript_lang}·{src}"
        f"{'（已截断）' if result.truncated else ''}\n"
        f"- 摘要模式：{mode_label}\n"
        f"- 摘要模型：{result.model}\n"
        f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M}\n\n"
        f"---\n\n"
    )
    full = header + result.text + "\n"

    print("\n" + "=" * 60)
    print(full)
    print("=" * 60)

    out_path = out or os.path.join(
        OUTPUT_DIR, f"{_safe_filename(video.title)}.md"
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(full)
    _log(f"摘要已写入：{out_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="分析 Bilibili / YouTube 视频，梳理核心观点摘要。"
    )
    p.add_argument("url", help="视频链接（Bilibili 或 YouTube）")
    p.add_argument(
        "--model",
        default=None,
        help="摘要模型 ID，默认 deepseek-chat，可设为 deepseek-reasoner",
    )
    p.add_argument("--out", default=None, help="输出 Markdown 路径")
    p.add_argument(
        "--cookies",
        default=None,
        help="从指定浏览器读取 cookie（chrome/edge/firefox），用于登录才可见的字幕",
    )
    p.add_argument(
        "--cookies-file",
        default=None,
        dest="cookies_file",
        help="Netscape 格式 cookies.txt 路径（比读浏览器更稳，推荐 B站 使用）",
    )
    p.add_argument(
        "--mode",
        default="auto",
        choices=["auto", "general", "stock"],
        help="摘要模式：auto 自动识别(默认)、general 通用观点、stock 股评策略"
        "（聚焦作者下一步计划与操作）",
    )
    p.add_argument(
        "--asr",
        default="auto",
        choices=["auto", "off"],
        help="无字幕时的语音识别回退：auto 自动转写(默认)、off 关闭",
    )
    p.add_argument(
        "--asr-model",
        default="small",
        dest="asr_model",
        choices=["tiny", "base", "small", "medium", "large-v3"],
        help="ASR 模型规格，默认 small；medium/large-v3 更准但更慢更占内存",
    )
    return p


def main() -> None:
    args = build_parser().parse_args()
    sys.exit(
        run(
            args.url,
            args.model,
            args.out,
            args.cookies,
            args.cookies_file,
            args.mode,
            args.asr,
            args.asr_model,
        )
    )


if __name__ == "__main__":
    main()
