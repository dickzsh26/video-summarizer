# video-summarizer

English | [简体中文](README_zh.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/downloads/)

Turn a Bilibili / YouTube video link into a structured summary: fetch subtitles, and when there are none, transcribe the audio **fully locally** with Whisper — then let an LLM write the notes.

> **Open-Source Attribution & License Boundary Notice**
> All original code, assets, and documentation in this repository are licensed under the **[MIT License](LICENSE)**.
> Summarization delegates to an **externally configured** OpenAI-compatible LLM API (e.g. DeepSeek) with your own API key — a proprietary cloud service that is **not** vendored, affiliated, or endorsed. This is an independent, unofficial tool not affiliated with Bilibili or YouTube; you are responsible for complying with each platform's terms of service.
> See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for complete third-party attributions.

## What it does

Given a video URL, it automatically:

1. Fetches metadata and subtitles with **yt-dlp**; Bilibili's AI subtitles (invisible to yt-dlp) are fetched directly through Bilibili's player API using your login cookie;
2. Picks the best subtitle track by language priority (`zh-Hans > zh-Hant > zh > en`), human subtitles preferred over auto-generated ones;
3. Sends the transcript to an OpenAI-compatible chat API and returns a structured Markdown summary;
4. Prints it to the terminal and writes `output/<title>.md`.

**No subtitles at all?** An automatic ASR fallback downloads the audio stream and transcribes it with **faster-whisper, entirely on your machine** (default `small`, CPU int8). Transcripts are cached in `output/.asr_cache/` so re-runs are instant.

## Summary modes (`--mode`, default `auto`)

| Mode | Focus |
|---|---|
| `general` | One-line overview / key points / key arguments / conclusion |
| `stock` | Stock-review videos: the author's **next moves and trading plan** (targets, entry/exit conditions, position & stop management, signals to watch); emotional filler is dampened |
| `auto` | Detects stock-review vocabulary (>= 4 keyword hits) and switches automatically |

Stock-mode output always carries a "not investment advice" disclaimer.

## Install

Python 3.11+:

```bash
pip install -r requirements.txt
# Optional, only for the no-subtitle ASR fallback (fully local inference):
pip install faster-whisper
```

## Configure

Copy `.env.example` to `.env` and fill in your API key:

```ini
DEEPSEEK_API_KEY=sk-xxxx
# Optional:
DEEPSEEK_BASE_URL=https://api.deepseek.com
```

Any OpenAI-compatible endpoint works — override `DEEPSEEK_BASE_URL` and pick the model with `--model` or the `SUMMARIZER_MODEL` env var (default `deepseek-chat`). **Never commit `.env` or `cookies.txt`** — both are gitignored.

## Usage

```bash
# Simplest: just give it a link
python main.py "https://www.bilibili.com/video/BVxxxxxxx"

# Stronger model + custom output path
python main.py "https://youtu.be/xxxx" --model deepseek-reasoner --out output/my.md

# Subtitles that require login (common for Bilibili AI subtitles), via cookies.txt
python main.py "https://www.bilibili.com/video/BVxxxxxxx" --cookies-file cookies.txt

# Force stock-review mode
python main.py "<url>" --cookies-file cookies.txt --mode stock

# Disable the ASR fallback
python main.py "<url>" --asr off
```

### Parameters

| Parameter | Description |
|---|---|
| `url` | Video URL (required) |
| `--model` | Summary model ID, default `deepseek-chat` |
| `--out` | Output Markdown path, default `output/<title>.md` |
| `--mode` | `auto` (default) / `general` / `stock` |
| `--asr` | No-subtitle fallback: `auto` (default) / `off` |
| `--asr-model` | Whisper size: `small` (default), `medium`, `large-v3` |
| `--cookies` | Read cookies from a browser (`chrome`/`edge`/`firefox`) |
| `--cookies-file` | Netscape-format `cookies.txt` path — **recommended for Bilibili** |

### About Bilibili `cookies.txt`

Bilibili's CC / AI subtitle API requires a logged-in session. The easiest way to produce a `cookies.txt` is a browser extension such as "Get cookies.txt LOCALLY". Without an extension, you can hand-write a single line containing only `SESSDATA`: F12 → Application → Cookies → `bilibili.com` → copy the `SESSDATA` value:

```text
# Netscape HTTP Cookie File
.bilibili.com	TRUE	/	FALSE	1800000000	SESSDATA	<your SESSDATA value>
```

Columns are Tab-separated. `SESSDATA` is a login credential — never share or commit it (already gitignored). Note that recent Chrome/Edge versions encrypt cookies at the OS level, so reading cookies directly from the browser may fail; `cookies.txt` is the reliable path.

## Subtitle sources & known limitations

- **Human CC subtitles**: fetched directly, best quality.
- **Auto-generated only**: YouTube auto captions work; the summary notes "auto-generated, may contain recognition errors".
- **No subtitles at all**: local ASR fallback (see above) — much slower than fetching, CPU transcription time scales with video length.
- **Bilibili requires login**: without a cookie, yt-dlp sees no subtitle tracks at all; yt-dlp cannot fetch Bilibili's AI subtitles even when logged in — the direct API fallback (`summarizer/bilibili.py`) covers that case.
- **YouTube rate limiting (429)**: subtitle endpoints throttle datacenter/proxy IPs; a residential IP or a later retry usually resolves it.
- The summary prompt only uses the transcript — it distinguishes facts from opinions and does not invent content.

## Project layout

```text
video-summarizer/
├── main.py                 # CLI entry: fetch → fallback → ASR → summarize → write
├── summarizer/
│   ├── fetcher.py          # yt-dlp fetching + json3/vtt/srt/ttml parsing
│   ├── bilibili.py         # Bilibili AI-subtitle direct API (yt-dlp can't see them)
│   ├── transcript.py       # YouTube subtitle fallback (youtube_transcript_api)
│   ├── asr.py              # faster-whisper local transcription + cache
│   └── summarize.py        # prompt building + OpenAI-compatible API call (general/stock)
├── tests/
│   ├── test_parsing.py          # offline parsing/platform-detection tests
│   ├── test_summarize_wiring.py # offline prompt-building/truncation tests
│   └── live_fetch_check.py      # network smoke test (fetch only, no API cost)
├── output/                 # generated summaries (gitignored)
├── requirements.txt
└── .env.example
```

## Tests

```bash
python tests/test_parsing.py
python tests/test_summarize_wiring.py
# Network smoke test (subtitle fetching only, no LLM cost):
python tests/live_fetch_check.py "https://www.youtube.com/watch?v=xxxx"
```

## License

[MIT](LICENSE)
