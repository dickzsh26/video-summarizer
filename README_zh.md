# video-summarizer

[English](README.md) | 简体中文

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/downloads/)

把 B站 / YouTube 视频链接变成结构化摘要：抓字幕，没字幕就**全本地** Whisper 转写，再交给 LLM 出笔记。

> **开源致谢与协议边界说明**
> 本仓库中的全部原创代码、资源与文档采用 **[MIT License](LICENSE)** 开源。
> 摘要生成通过**外部配置**的 OpenAI 兼容 LLM 接口（如 DeepSeek）完成，需自备 API Key——为专有云服务，本仓库**未打包**、亦无任何隶属或背书关系。本项目为独立非官方工具，与 B站 / YouTube 无关联；使用时请自行遵守各平台服务条款。
> 完整第三方依赖与服务声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 功能

输入一个视频链接（B站或 YouTube），自动：

1. 用 yt-dlp 抓取视频元数据与字幕；B站的 AI 字幕 yt-dlp 抓不到，会自动改走 B站接口直连（需登录 cookie）；
2. 按语言优先级（`zh-Hans > zh-Hant > zh > en`）挑选最佳字幕轨，人工字幕优先于自动字幕；
3. 把字幕交给 OpenAI 兼容接口，输出结构化的中文摘要；
4. 结果打印到终端并写入 `output/<标题>.md`。

**完全没字幕？** 自动走 ASR 兜底：下载音频流，用 **faster-whisper 在本机转写**（默认 `small`，CPU int8），转写结果缓存在 `output/.asr_cache/`，同视频重跑直接命中。

## 摘要模式（`--mode`，默认 `auto` 自动识别）

| 模式 | 侧重点 |
|---|---|
| `general` | 一句话概述 / 核心观点 / 关键论据 / 结论 |
| `stock` | 股评视频：聚焦作者的**下一步操作计划与交易策略**（看多看空品种、进出场条件、仓位与止盈止损、观察信号），弱化情绪化表达 |
| `auto` | 按股评关键词命中数（>= 4 命中）自动切换 |

股评模式输出固定附带「不构成投资建议」。

## 安装

Python 3.11+：

```bash
pip install -r requirements.txt
# 可选，仅无字幕时的 ASR 兜底需要（推理全本地）：
pip install faster-whisper
```

## 配置

复制 `.env.example` 为 `.env`，填入 API Key：

```ini
DEEPSEEK_API_KEY=sk-xxxx
# 可选：
DEEPSEEK_BASE_URL=https://api.deepseek.com
```

任何 OpenAI 兼容接口都可用——改 `DEEPSEEK_BASE_URL`，用 `--model` 或环境变量 `SUMMARIZER_MODEL` 选模型（默认 `deepseek-chat`）。**`.env` 与 `cookies.txt` 严禁提交**（均已被 gitignore）。

## 使用

```bash
# 最简单：给一个链接
python main.py "https://www.bilibili.com/video/BVxxxxxxx"

# 指定更强的模型和输出路径
python main.py "https://youtu.be/xxxx" --model deepseek-reasoner --out output/my.md

# 需要登录才可见的字幕（B站 AI 字幕常见），用 cookies.txt
python main.py "https://www.bilibili.com/video/BVxxxxxxx" --cookies-file cookies.txt

# 股评视频，强制股评模式
python main.py "<url>" --cookies-file cookies.txt --mode stock

# 关闭 ASR 兜底
python main.py "<url>" --asr off
```

### 参数

| 参数 | 说明 |
|---|---|
| `url` | 视频链接（必填） |
| `--model` | 摘要模型 ID，默认 `deepseek-chat`，可用 `deepseek-reasoner` |
| `--out` | 输出 Markdown 路径，默认 `output/<标题>.md` |
| `--mode` | `auto`(默认) / `general` / `stock` |
| `--asr` | 无字幕时的 ASR 兜底：`auto`(默认) / `off` |
| `--asr-model` | Whisper 规格：`small`(默认)、`medium`、`large-v3` |
| `--cookies` | 从浏览器读 cookie（`chrome`/`edge`/`firefox`） |
| `--cookies-file` | Netscape 格式 `cookies.txt` 路径，**B站推荐** |

### 关于 B站 cookies.txt

B站的 CC / AI 字幕接口要求登录态。导出 `cookies.txt` 最简单的办法是浏览器扩展（如 "Get cookies.txt LOCALLY"）。若没有扩展，也可手动只填一个 `SESSDATA`：F12 → Application → Cookies → `bilibili.com` → 复制 `SESSDATA` 的值，写成一行 Netscape 格式：

```
# Netscape HTTP Cookie File
.bilibili.com	TRUE	/	FALSE	1800000000	SESSDATA	<你的SESSDATA值>
```

列之间是 Tab。`SESSDATA` 是登录凭证，不要外发或提交（已被 `.gitignore` 忽略）。注意新版 Chrome/Edge 对 cookie 做了系统级加密，直接从浏览器读 cookie 可能失败，`cookies.txt` 是更稳的路径。

## 字幕来源与已知限制

- **有人工 CC 字幕**：直接抓取，质量最好。
- **只有自动字幕**：YouTube 自动字幕可用，摘要会标注「自动生成，可能有识别误差」。
- **完全没字幕**：走本地 ASR 兜底（见上）；比抓字幕慢得多，CPU 转写耗时与视频时长正相关。
- **B站需登录**：未登录时 yt-dlp 看不到任何字幕轨；且 yt-dlp 即使登录也抓不到 B站 AI 字幕——由接口直连兜底（`summarizer/bilibili.py`）覆盖。
- **YouTube 限流（429）**：数据中心/代理 IP 容易触发，换住宅 IP 或稍后重试通常可解。
- 摘要提示只依据字幕归纳、区分事实与观点，不臆造内容。

## 项目结构

```
video-summarizer/
├── main.py                 # CLI 入口：抓取 → 回退 → ASR → 摘要 → 写文件
├── summarizer/
│   ├── fetcher.py          # yt-dlp 抓取 + json3/vtt/srt/ttml 解析
│   ├── bilibili.py         # B站 AI 字幕接口直连（yt-dlp 抓不到的兜底）
│   ├── transcript.py       # YouTube 字幕回退（youtube_transcript_api）
│   ├── asr.py              # faster-whisper 本地转写 + 缓存
│   └── summarize.py        # 提示构造 + OpenAI 兼容接口调用（通用/股评）
├── tests/
│   ├── test_parsing.py          # 离线解析/平台识别单测
│   ├── test_summarize_wiring.py # 离线提示构建/截断单测
│   └── live_fetch_check.py      # 联网冒烟测试（只测抓取，不花 API 额度）
├── output/                 # 生成的摘要（gitignore）
├── requirements.txt
└── .env.example
```

## 测试

```bash
python tests/test_parsing.py
python tests/test_summarize_wiring.py
# 联网冒烟测试（只测字幕抓取，不调 LLM）：
python tests/live_fetch_check.py "https://www.youtube.com/watch?v=xxxx"
```

## License

[MIT](LICENSE)
