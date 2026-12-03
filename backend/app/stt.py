"""Standalone speech-to-text: any audio or video file in, transcript out.

The clip pipeline only ever shows a transcript slice of a chosen moment. This
module runs Whisper on its own so a file can be transcribed without picking
clips, on audio-only files too.
"""
from __future__ import annotations

import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .config import DATA_DIR, load_settings
from .hinglish import romanize_transcript
from .transcribe import transcribe

STT_DIR = DATA_DIR / "stt"
STT_DIR.mkdir(parents=True, exist_ok=True)

_tasks: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()
_queue: queue.Queue[str] = queue.Queue()
_worker: threading.Thread | None = None


def _start_worker() -> None:
    global _worker
    if _worker and _worker.is_alive():
        return
    _worker = threading.Thread(target=_loop, name="stt-worker", daemon=True)
    _worker.start()


def _public(task: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in task.items() if key != "path"}


def _loop() -> None:
    while True:
        task_id = _queue.get()
        try:
            _run(task_id)
        except Exception as exc:  # noqa: BLE001 - report every failure to the client
            with _lock:
                task = _tasks.get(task_id)
                if task:
                    task.update(status="error", stage="Failed", error=str(exc)[:800] or "Transcription failed.")
        finally:
            _queue.task_done()


def _run(task_id: str) -> None:
    with _lock:
        task = _tasks.get(task_id)
        if not task:
            return
        task.update(status="processing", stage="Preparing audio…", progress=2)
        source = Path(task["path"])
        language = task["language"]

    settings = load_settings()

    def on_progress(stage: str, progress: float) -> None:
        with _lock:
            current = _tasks.get(task_id)
            if current:
                current.update(stage=stage, progress=max(2.0, min(97.0, progress)))

    result = transcribe(
        source,
        settings["whisper_model"],
        settings["whisper_device"],
        language,
        on_progress,
    )

    raw = result["segments"]
    before = [str(segment.get("text", "")).strip() for segment in raw]
    original = " ".join(before).strip()
    hinglish = romanize_transcript(result)
    text = " ".join(str(segment.get("text", "")).strip() for segment in raw).strip()
    # Keep both spellings per line so the reader can flip between them.
    segments = [
        {
            "start": float(segment.get("start", 0)),
            "end": float(segment.get("end", 0)),
            "text": str(segment.get("text", "")).strip(),
            "original": original_text,
        }
        for segment, original_text in zip(raw, before)
    ]

    with _lock:
        current = _tasks.get(task_id)
        if current:
            current.update(
                status="done",
                stage="Done",
                progress=100,
                language=result["language"],
                duration=result["duration"],
                device=result["device"],
                hinglish=hinglish,
                text=text,
                original=original,
                words=len(result["words"]),
                segments=segments,
            )

    # The upload was only needed for transcription.
    try:
        source.unlink(missing_ok=True)
        source.parent.rmdir()
    except OSError:
        pass


def submit(path: Path, name: str, language: str) -> dict[str, Any]:
    task = {
        "id": uuid.uuid4().hex[:12],
        "name": name,
        "status": "queued",
        "stage": "Waiting to start",
        "progress": 0,
        "error": "",
        "created_at": time.time(),
        "language": language,
        "duration": 0.0,
        "device": "",
        "hinglish": False,
        "text": "",
        "original": "",
        "words": 0,
        "segments": [],
        "path": str(path),
    }
    with _lock:
        _tasks[task["id"]] = task
    _start_worker()
    _queue.put(task["id"])
    return _public(task)


def get(task_id: str) -> dict[str, Any] | None:
    with _lock:
        task = _tasks.get(task_id)
        return _public(task) if task else None


def delete(task_id: str) -> bool:
    with _lock:
        task = _tasks.pop(task_id, None)
    if not task:
        return False
    folder = Path(task["path"]).parent
    if folder != STT_DIR:
        for child in folder.glob("*"):
            child.unlink(missing_ok=True)
        if folder.exists():
            folder.rmdir()
    return True


def _stamp(seconds: float) -> str:
    total = max(0.0, float(seconds))
    hours = int(total // 3600)
    minutes = int((total % 3600) // 60)
    secs = int(total % 60)
    millis = int(round((total - int(total)) * 1000))
    if millis == 1000:
        secs += 1
        millis = 0
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def as_srt(task: dict[str, Any]) -> str:
    blocks = []
    for index, segment in enumerate(task.get("segments") or [], start=1):
        body = str(segment.get("text", "")).strip()
        if not body:
            continue
        blocks.append(
            f"{index}\n{_stamp(segment.get('start', 0))} --> {_stamp(segment.get('end', 0))}\n{body}\n"
        )
    return "\n".join(blocks)


def as_text(task: dict[str, Any]) -> str:
    lines = []
    for segment in task.get("segments") or []:
        body = str(segment.get("text", "")).strip()
        if not body:
            continue
        start = float(segment.get("start", 0))
        lines.append(f"[{int(start // 60):02d}:{int(start % 60):02d}] {body}")
    return "\n".join(lines) + ("\n" if lines else "")
