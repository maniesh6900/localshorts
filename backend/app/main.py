from __future__ import annotations

import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import editor, llm, media, pipeline, stt, store
from .config import (
    DATA_DIR,
    ROOT,
    ensure_dirs_for_job,
    has_nvenc,
    load_settings,
    media_url,
    save_settings,
)

app = FastAPI(title="LocalShorts", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/media", StaticFiles(directory=DATA_DIR), name="media")


@app.on_event("startup")
def _startup() -> None:
    store.init_db()
    pipeline.start_worker()
    editor.start_worker()


@app.get("/api/system")
def system_info() -> dict[str, Any]:
    settings = load_settings()
    ollama = llm.ping(settings)
    return {
        "ollama": ollama,
        "settings": settings,
        "encoder": "nvenc" if has_nvenc() else "x264",
        "queue": pipeline.queue_depth(),
        "worker": pipeline.worker_alive(),
        "whisper_loaded": True,
    }


@app.get("/api/settings")
def read_settings() -> dict[str, Any]:
    return load_settings()


@app.put("/api/settings")
def write_settings(patch: dict[str, Any]) -> dict[str, Any]:
    return save_settings(patch)


def _with_source_url(job: dict[str, Any]) -> dict[str, Any]:
    """Add a browser-reachable URL for the original upload so the OpenCut
    handoff can open the uncropped, uncaptioned source instead of the render."""
    source_path = job.get("source_path") or ""
    job["source_media_url"] = ""
    if source_path:
        path = Path(source_path)
        if path.is_file():
            try:
                job["source_media_url"] = media_url(path)
            except ValueError:
                job["source_media_url"] = ""
    return job


@app.get("/api/jobs")
def jobs() -> list[dict[str, Any]]:
    return [_with_source_url(job) for job in store.list_jobs()]


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: str) -> dict[str, Any]:
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return _with_source_url(job)


@app.post("/api/jobs", status_code=201)
async def create_job(
    url: str = Form(""),
    clip_count: int = Form(5),
    min_length: int = Form(20),
    max_length: int = Form(60),
    framing: str = Form("blur"),
    category: str = Form("general"),
    captions: bool = Form(True),
    language: str = Form("auto"),
    ai_passes: int = Form(3),
    file: UploadFile | None = None,
) -> dict[str, Any]:
    url = url.strip()
    if not url and not file:
        raise HTTPException(400, "Paste a video link or choose a file first.")
    if framing not in ("blur", "crop", "gaming"):
        framing = "blur"

    options = {
        "clip_count": max(1, min(15, clip_count)),
        "min_length": max(8, min(90, min_length)),
        "max_length": max(10, min(120, max_length)),
        "framing": framing,
        "category": category if category in llm.CATEGORY_GUIDES else "general",
        "captions": captions,
        "language": language or "auto",
        "ai_passes": max(1, min(4, ai_passes)),
    }
    if options["max_length"] <= options["min_length"]:
        options["max_length"] = options["min_length"] + 15

    if file:
        job = store.new_job(options, "upload")
        title = Path(file.filename or "video").stem
        source_dir, _ = ensure_dirs_for_job(job["id"])
        suffix = Path(file.filename or "video.mp4").suffix or ".mp4"
        target = source_dir / f"source{suffix}"
        with target.open("wb") as handle:
            shutil.copyfileobj(file.file, handle, length=1024 * 1024)
        store.update_job(job["id"], source_path=str(target), title=title)
    else:
        job = store.new_job(options, "url", url)
        store.update_job(job["id"], title=url[:90])

    pipeline.enqueue(job["id"])
    return store.get_job(job["id"]) or job


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str) -> dict[str, Any]:
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    store.update_job(job_id, status="queued", stage="Waiting to start", progress=0, error="", log=[], clips=[])
    pipeline.enqueue(job_id)
    return store.get_job(job_id) or job


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str) -> dict[str, bool]:
    if not store.delete_job(job_id):
        raise HTTPException(404, "Job not found")
    pipeline.cleanup_job(job_id)
    return {"deleted": True}


@app.post("/api/jobs/{job_id}/clips/{index}/render")
def render_edited_clip(
    job_id: str,
    index: int,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Re-render one finished clip with trim, framing, caption and audio edits."""
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    if job["status"] != "done":
        raise HTTPException(409, "Wait for this project to finish before editing its clips.")
    try:
        return editor.enqueue(job, index, payload or {})
    except editor.EditorError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/jobs/{job_id}/clips/import", status_code=201)
async def import_edited_clip(
    job_id: str,
    file: UploadFile,
    title: str = Form(""),
) -> dict[str, Any]:
    """Add a clip exported from the bundled editor to this project's clips."""
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")

    source_dir, _ = ensure_dirs_for_job(job_id)
    clips = list(job.get("clips") or [])
    index = max((int(c.get("index", -1)) for c in clips), default=-1) + 1
    suffix = Path(file.filename or "clip.mp4").suffix.lower() or ".mp4"
    # The export is the new clip's source: the worker re-renders it with the
    # project's captions and framing, so the raw file stays out of the clip zip.
    target = source_dir / f"edited_{index + 1:02d}{suffix}"
    with target.open("wb") as handle:
        shutil.copyfileobj(file.file, handle, length=1024 * 1024)
    if not target.exists() or target.stat().st_size == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(400, "The exported clip was empty.")
    try:
        info = media.video_info(target)
    except (OSError, RuntimeError) as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(400, str(exc)) from exc

    duration = round(float(info["duration"]), 2)
    thumb = media.make_thumbnail(target, min(1.2, max(0.1, duration / 3)))
    version = int(time.time() * 1000)
    name = title.strip() or f"Edited clip {index + 1}"
    options = job.get("options") or {}
    framing = options.get("framing") or "blur"
    captions = bool(options.get("captions", True))
    clip = {
        "index": index,
        "start": 0.0,
        "end": duration,
        "duration": duration,
        "score": 0,
        "title": name,
        "hook": "",
        "reason": "",
        "caption": "",
        "transcript": "",
        "url": f"{media_url(target)}?v={version}",
        "thumbnail": f"{media_url(thumb)}?v={version}" if thumb.exists() else "",
        "source": "edited",
        # Lets the edit endpoint re-render this clip from the exported file.
        "edit_source": str(target),
        "orig_start": 0.0,
        "orig_end": duration,
        "words": [],
        "focus": [],
        "framing": framing,
        "captions": captions,
        "has_audio": info["has_audio"],
        "version": version,
        # Plays the export right away while the worker adds the project's
        # subtitles and layout in the background.
        "rendering": True,
        "render_progress": 5,
        "render_stage": "Adding subtitles and layout…",
        "render_error": "",
    }
    store.update_job(job_id, clips=[*clips, clip])
    store.append_log(job_id, f"Added an edited clip from the editor ({name}).")
    editor.enqueue_import(job_id, index)
    return clip


@app.get("/api/jobs/{job_id}/download")
def download_zip(job_id: str) -> FileResponse:
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    clip_dir = DATA_DIR / "clips" / job_id
    if not clip_dir.exists():
        raise HTTPException(404, "No clips for this job")
    archive = clip_dir / f"localshorts-{job_id}"
    zip_path = Path(shutil.make_archive(str(archive), "zip", root_dir=clip_dir))
    return FileResponse(zip_path, filename=f"localshorts-{job_id}.zip")


@app.post("/api/stt", status_code=201)
async def create_stt(
    file: UploadFile,
    language: str = Form("auto"),
) -> dict[str, Any]:
    """Transcribe one audio or video file without running the clip pipeline."""
    folder = stt.STT_DIR / uuid.uuid4().hex[:12]
    folder.mkdir(parents=True, exist_ok=True)
    name = Path(file.filename or "audio").name
    target = folder / f"input{Path(name).suffix or '.mp3'}"
    try:
        with target.open("wb") as handle:
            shutil.copyfileobj(file.file, handle, length=1024 * 1024)
    except OSError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(500, f"Could not save the file: {exc}") from exc
    if not target.exists() or target.stat().st_size == 0:
        shutil.rmtree(folder, ignore_errors=True)
        raise HTTPException(400, "That file is empty.")
    return stt.submit(target, name, language or "auto")


@app.get("/api/stt/{task_id}")
def read_stt(task_id: str) -> dict[str, Any]:
    task = stt.get(task_id)
    if not task:
        raise HTTPException(404, "Transcription not found. It may have been cleared.")
    return task


def _stt_done(task_id: str) -> dict[str, Any]:
    task = stt.get(task_id)
    if not task:
        raise HTTPException(404, "Transcription not found.")
    if task["status"] != "done":
        raise HTTPException(409, "This transcription has not finished yet.")
    return task


def _download_name(task: dict[str, Any], suffix: str) -> str:
    stem = Path(str(task.get("name") or "transcript")).stem
    safe = re.sub(r"[^\w.-]+", "-", stem, flags=re.UNICODE).strip("-.") or "transcript"
    return f"{safe}.{suffix}"


@app.get("/api/stt/{task_id}/srt")
def read_stt_srt(task_id: str) -> PlainTextResponse:
    task = _stt_done(task_id)
    return PlainTextResponse(
        stt.as_srt(task),
        media_type="application/x-subrip; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{_download_name(task, "srt")}"'},
    )


@app.get("/api/stt/{task_id}/txt")
def read_stt_text(task_id: str) -> PlainTextResponse:
    task = _stt_done(task_id)
    return PlainTextResponse(
        stt.as_text(task),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{_download_name(task, "txt")}"'},
    )


@app.delete("/api/stt/{task_id}")
def delete_stt(task_id: str) -> dict[str, bool]:
    if not stt.delete(task_id):
        raise HTTPException(404, "Transcription not found.")
    return {"deleted": True}

@app.get("/heath")
def get_health():
    return {"msg" :"everything is seems FINE>>"}


# Production: serve the built frontend when it exists (dev uses Vite on :5173).
_frontend = ROOT.parent / "frontend" / "dist"
if _frontend.exists():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
