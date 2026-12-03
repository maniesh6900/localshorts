# LocalShorts

Turn long videos (podcasts, interviews, webinars, streams) into vertical 9:16 shorts — entirely on your own machine.
The AI finds the strongest moments with **Ollama**, transcribes with **faster-whisper**, and renders reframed,
captioned clips with **FFmpeg**.

No accounts, no cloud, no API keys. Video never leaves your disk.

## What it does

- **Paste a link or upload a file.** YouTube (via yt-dlp) or MP4 / MOV / MKV / WebM.
- **Finds the hooks.** Ollama ranks the transcript and returns 3–10 moments with a title, hook line, caption and virality score.
  Long videos are analyzed in chunks so the model never runs out of context.
- **Reframes to 9:16** with a blurred backdrop (nothing is cropped away) or a fill-the-frame crop.
- **Burns in TikTok-style captions**, three words at a time, highlighting each word as it is spoken.
- **Adds a hook headline** over the first few seconds.
- **Review, download, copy captions.** Per-clip MP4s or one ZIP for the whole project.
- **Hardware aware.** Uses NVENC when an NVIDIA GPU is available, otherwise x264. Whisper falls back to CPU automatically.

## Requirements

| Tool | Why |
| --- | --- |
| Python 3.12 + [uv](https://docs.astral.sh/uv/) | backend |
| Node 20+ | frontend |
| FFmpeg on `PATH` | cutting and rendering |
| [Ollama](https://ollama.com/) running | picking the moments |

Pull a model that follows JSON instructions (7B–14B works best):

```bash
ollama pull qwen2.5:7b
```

`qwen2.5:7b` is a good default; `llama3.1:8b`, `gemma2:9b` or bigger also work. Tiny models (1–3B) often return
malformed JSON. You can change the model any time in Settings.

## Setup

```bash
# backend
cd backend
uv venv --python 3.12
uv pip install -r requirements.txt

# frontend
cd ../frontend
npm install
```

## Run

Two terminals:

```bash
# terminal 1
cd backend
.venv/Scripts/python.exe run.py        # Windows
# .venv/bin/python run.py              # macOS / Linux
```

```bash
# terminal 2
cd frontend
npm run dev
```

Open **http://localhost:5173**.

On Windows you can also double-click `start.bat`; on macOS/Linux run `./start.sh`.

### Single-server mode (optional)

```bash
cd frontend && npm run build
cd ../backend && .venv/Scripts/python.exe run.py
```

Then http://localhost:8000 serves the built UI and the API together.

## Using it

1. Drop a video or paste a link.
2. Pick how many clips, how long, framing and language.
3. Hit **Generate clips** and watch the four stages: Prepare → Transcribe → Find moments → Render.
4. Play each clip, download it, or copy its title + caption. **Download all** gives you a ZIP.

Per-project processing logs live under **Activity log** on the project page.

## Settings

| Setting | Notes |
| --- | --- |
| Ollama URL | `http://localhost:11434` by default |
| Model | empty means “first installed model”; pick one explicitly for predictable results |
| Whisper model | `tiny` … `large-v3`. `small` is the sweet spot; `large-v3` is slow on CPU |
| Device | Auto tries CUDA first and falls back to CPU |
| Language | “Detect automatically” unless Whisper mishears |

## How it works

```
source ──► faster-whisper (word timestamps) ──► Ollama (pick moments, JSON)
       ──► FFmpeg: cut + 9:16 reframe + ASS subtitles + hook overlay ──► MP4
```

- The moment picker sends **text only** — never frames or video — to your local Ollama.
- Captions are generated as ASS with per-word karaoke timing and burned in during the render.
- If the model returns nothing usable, the app falls back to evenly spaced moments and says so in the activity log.
- Files live in `backend/data/` (`sources/` keeps originals, `clips/` holds rendered MP4s). Deleting a project removes both.

## Performance notes

- First transcription downloads the Whisper model (a few hundred MB, once).
- CUDA transcription needs cuDNN libraries; if they're missing the app quietly uses CPU (`int8`).
- On a GTX/RTX card, rendering a 45s vertical clip with NVENC takes seconds instead of tens of seconds on CPU.
- A 1-hour video means a long transcription pass — start with shorter sources to get a feel for the speed.

## Troubleshooting

**“Ollama is not reachable”** — run `ollama serve` (or open the Ollama app) and check Settings → Connected.

**Clips are evenly spaced, not AI-picked** — the model failed to produce valid JSON. Try a 7B+ instruct model,
or check the activity log for the exact error.

**“Sign in to confirm you're not a bot”** — YouTube wants cookies from a signed-in browser. Open
Settings → YouTube access and pick the browser you're logged in to YouTube with (close that browser first if the
cookie store is locked), or export a `cookies.txt` with a browser extension and paste its path into *Cookie file*.
Then retry the project.

**YouTube download fails** — yt-dlp needs updating occasionally: `uv pip install -U yt-dlp` inside `backend/.venv`.
Some videos are region/age restricted and simply cannot be fetched.

**Rendering fails on a specific file** — check the project's error message. Exotic codecs are the usual cause;
remux to MP4 with `ffmpeg -i in.mkv -c copy out.mp4` first.
