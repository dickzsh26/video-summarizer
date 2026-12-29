# Third-Party Notices & Open-Source Acknowledgments

`video-summarizer` is an original project licensed under the [MIT License](LICENSE).
It does **not** vendor or redistribute third-party source code, model weights, or
proprietary binaries. It interoperates with the following independent projects and
services.

---

## 1. Direct Library Dependencies

| Package | License | Role |
|---|---|---|
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Unlicense | Video metadata, subtitle track and audio stream fetching |
| [youtube-transcript-api](https://github.com/jdepoix/youtube-transcript-api) | MIT | YouTube subtitle fallback |
| [openai](https://github.com/openai/openai-python) | Apache-2.0 | Client SDK for the summarization LLM API (OpenAI-compatible endpoints) |
| [requests](https://github.com/psf/requests) | Apache-2.0 | HTTP client for subtitle download and Bilibili API calls |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | BSD-3-Clause | `.env` file loading |

## 2. Optional Components (installed separately, not in `requirements.txt`)

| Package | License | Role |
|---|---|---|
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | MIT | Fully local speech-to-text fallback when a video has no subtitles (Whisper models are downloaded from Hugging Face on first use) |

## 3. External Services (independent, not affiliated)

- **DeepSeek / any OpenAI-compatible LLM endpoint** — proprietary cloud services. You
  supply your own API key; usage is bound by the respective provider's terms. This
  project is independent and unofficial, and is not endorsed by or sponsored by any
  LLM provider.
- **Bilibili / YouTube** — content and subtitles are fetched through their public
  endpoints using your own credentials. You are responsible for complying with each
  platform's terms of service and applicable laws when using this tool.

## 4. Historical Design References

None. All code in this repository is original.
