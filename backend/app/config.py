from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SOURCES_DIR = DATA_DIR / "sources"
CLIPS_DIR = DATA_DIR / "clips"
DB_PATH = DATA_DIR / "localshorts.db"
SETTINGS_PATH = DATA_DIR / "settings.json"

for _dir in (DATA_DIR, SOURCES_DIR, CLIPS_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS: dict[str, Any] = {
    "ollama_url": "http://localhost:11434",
    "ollama_model": "",  # empty = first model returned by Ollama
    "whisper_model": "small",
    "whisper_device": "auto",  # auto | cpu | cuda
    "language": "auto",  # auto or ISO code such as "en"
    "cookies_from_browser": "",  # chrome | firefox | edge | safari | opera | brave | "" = off
    "cookies_file": "",  # path to an exported Netscape cookies.txt, "" = off
    # Scene tagging with LFM3-Omni: laughter, applause and on-screen action fed
    # to the clip LLM as text. Off by default; needs requirements-omni.txt.
    "context_tagger": False,
    "context_model": "LiquidAI/LFM3-Omni-2B",
    "context_max_windows": 16,  # 90s windows per video; long videos are spread
}

_lock = threading.Lock()


def load_settings() -> dict[str, Any]:
    with _lock:
        if SETTINGS_PATH.exists():
            try:
                saved = json.loads(SETTINGS_PATH.read_text("utf-8"))
                return {**DEFAULT_SETTINGS, **saved}
            except (json.JSONDecodeError, OSError):
                pass
        return dict(DEFAULT_SETTINGS)


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    merged = {**load_settings(), **{k: v for k, v in patch.items() if k in DEFAULT_SETTINGS}}
    with _lock:
        SETTINGS_PATH.write_text(json.dumps(merged, indent=2), "utf-8")
    return merged


_ffmpeg_cache: dict[str, bool] = {}


def ffmpeg_path() -> str:
    return shutil.which("ffmpeg") or "ffmpeg"


def ffprobe_path() -> str:
    return shutil.which("ffprobe") or "ffprobe"


def has_nvenc() -> bool:
    """True when this machine can actually encode with h264_nvenc."""
    if "nvenc" in _ffmpeg_cache:
        return _ffmpeg_cache["nvenc"]
    ok = False
    try:
        import subprocess

        result = subprocess.run(
            [
                ffmpeg_path(), "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
                "-frames:v", "1", "-c:v", "h264_nvenc", "-f", "null", "-",
            ],
            capture_output=True,
            timeout=30,
        )
        ok = result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    _ffmpeg_cache["nvenc"] = ok
    return ok


MEDIA_URL_PREFIX = "/media"


def media_url(path: Path) -> str:
    rel = path.resolve().relative_to(DATA_DIR.resolve())
    return f"{MEDIA_URL_PREFIX}/{rel.as_posix()}"


def ensure_dirs_for_job(job_id: str) -> tuple[Path, Path]:
    src = SOURCES_DIR / job_id
    clips = CLIPS_DIR / job_id
    src.mkdir(parents=True, exist_ok=True)
    clips.mkdir(parents=True, exist_ok=True)
    return src, clips
