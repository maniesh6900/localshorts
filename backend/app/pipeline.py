from __future__ import annotations

import queue
import threading
import time
import traceback
from pathlib import Path
from typing import Any

from . import context, focus, llm, media, store
from .config import CLIPS_DIR, SOURCES_DIR, ensure_dirs_for_job, load_settings, media_url
from .hinglish import has_devanagari, romanize_transcript, to_hinglish
from .transcribe import transcribe

_jobs: queue.Queue[str] = queue.Queue()
_worker: threading.Thread | None = None


def start_worker() -> None:
    global _worker
    if _worker and _worker.is_alive():
        return
    store.mark_interrupted()
    _worker = threading.Thread(target=_loop, name="clip-worker", daemon=True)
    _worker.start()


def enqueue(job_id: str) -> None:
    _jobs.put(job_id)


def _loop() -> None:
    while True:
        job_id = _jobs.get()
        try:
            _process(job_id)
        except Exception as exc:  # noqa: BLE001 - surface any pipeline failure
            traceback.print_exc()
            store.update_job(
                job_id,
                status="error",
                stage="Failed",
                error=str(exc)[:800] or exc.__class__.__name__,
            )
        finally:
            _jobs.task_done()


def _progress(job_id: str) -> media.ProgressFn:
    def update(stage: str, progress: float) -> None:
        store.update_job(job_id, stage=stage, progress=max(0.0, min(99.0, progress)))

    return update


def _process(job_id: str) -> None:
    job = store.get_job(job_id)
    if not job:
        return
    settings = load_settings()
    options = job["options"]
    progress = _progress(job_id)
    source_dir, clip_dir = ensure_dirs_for_job(job_id)

    store.update_job(job_id, status="processing", stage="Preparing video…", progress=2, error="")

    # 1. Get the source video locally
    if job["source_kind"] == "url":
        def downloading(stage: str, pct: float) -> None:
            progress(stage, min(30, pct))

        source_path, title = media.download(job["source_url"], source_dir, downloading, settings)
        store.append_log(job_id, f"Downloaded: {title or source_path.name}")
    else:
        source_path = Path(job["source_path"])
        title = job["title"]
        if not source_path.exists():
            raise RuntimeError("The uploaded file is missing from disk.")

    info = media.video_info(source_path)
    duration = info["duration"]
    if duration < 5:
        raise RuntimeError("This video is too short to clip (needs at least 5 seconds).")

    poster = source_dir / "poster.jpg"
    media.extract_poster(source_path, min(duration * 0.15, 30), poster)

    store.update_job(
        job_id,
        title=title or source_path.stem,
        duration=duration,
        source_path=str(source_path),
        progress=20,
    )

    # 2. Speech to text with word-level timestamps
    progress("Transcribing audio…", 22)
    transcript = transcribe(
        source_path,
        settings["whisper_model"],
        settings["whisper_device"],
        (options.get("language") or settings.get("language") or "auto"),
        progress,
    )
    store.append_log(
        job_id,
        f"Transcribed {len(transcript['words'])} words ({transcript['language']}) using {transcript['device'].upper()}.",
    )

    # Hindi script is transliterated to Hinglish so captions read in Latin letters.
    if romanize_transcript(transcript):
        store.append_log(job_id, "Converted Hindi captions to Hinglish.")

    # 2b. Optional: watch the video and listen to its soundtrack with LFM3-Omni
    # so laughter, applause and silent action become text lines the transcript
    # cannot provide. It is a hint only: a failure here never fails the job.
    events: list[dict[str, Any]] = []
    if context.enabled(settings):
        def tagging(stage: str, pct: float) -> None:
            progress(stage, 55 + max(0.0, min(100.0, pct)) / 100)

        progress("Tagging scenes (laughter, applause, action)…", 55)
        events, message = context.tag_scenes(source_path, duration, settings, tagging)
        store.append_log(job_id, message)

    # 3. Pick the moments with the local LLM, using the creator's past ratings
    # for this genre as a taste reference.
    category = str(options.get("category") or "general")
    references = store.feedback_examples(category)
    if references:
        store.append_log(
            job_id,
            f"Using {len(references)} rated clip(s) from past {category} videos as a reference.",
        )
    progress("Asking the AI for the best moments…", 55)
    clips, warning = llm.analyze(transcript, options, settings, progress, references, events)
    if warning:
        store.append_log(job_id, warning)
    if not clips:
        raise RuntimeError("No clip candidates were found in this video.")
    for clip in clips:
        for field in ("title", "hook", "caption", "reason"):
            if has_devanagari(str(clip.get(field, ""))):
                clip[field] = to_hinglish(str(clip[field]))
    store.append_log(job_id, f"Picked {len(clips)} moments to render.")

    # 3b. Let the AI review its own edits, several passes over each cut
    passes = max(1, min(4, int(options.get("ai_passes") or 3)))
    if passes > 1:
        def reviewing(stage: str, pct: float) -> None:
            progress(stage, 56 + (max(0.0, min(100.0, pct)) / 100) * 8)

        progress(f"Reviewing the cuts ({passes} passes)…", 56)
        clips, review_log = llm.refine(
            transcript, clips, options, settings, reviewing, passes, events
        )
        for line in review_log:
            store.append_log(job_id, line)
        for clip in clips:
            for field in ("title", "hook", "caption"):
                if has_devanagari(str(clip.get(field, ""))):
                    clip[field] = to_hinglish(str(clip[field]))

    words = transcript["words"]
    framing = options.get("framing") or "blur"
    captions = bool(options.get("captions", True))
    results: list[dict[str, Any]] = []

    # 4. Render each clip
    for index, clip in enumerate(clips):
        base = 65 + (index / max(1, len(clips))) * 33
        progress(f"Rendering clip {index + 1} of {len(clips)}…", base)
        start, end = clip["start"], clip["end"]
        clip_words = [w for w in words if w["end"] > start and w["start"] < end]
        out_path = clip_dir / f"clip_{index + 1:02d}.mp4"
        track = None
        webcam_box = None
        if framing == "crop":
            progress(f"Finding the speaker in clip {index + 1}…", base)
            track = focus.speaker_path(source_path, start, end)
            if track:
                cuts = len(track) - 1
                suffix = f" with {cuts} cut{'s' if cuts != 1 else ''} between speakers" if cuts else ""
                store.append_log(job_id, f"Framed clip {index + 1} on the person speaking{suffix}.")
        elif framing == "gaming":
            progress(f"Finding the webcam in clip {index + 1}…", base)
            webcam_box = focus.webcam_box(source_path, start, end)
            if webcam_box:
                store.append_log(job_id, f"Framed clip {index + 1} on the webcam overlay.")
            else:
                store.append_log(
                    job_id,
                    f"No facecam found for clip {index + 1} — framed it as a single crop instead.",
                )
        media.render_clip(
            source_path,
            out_path,
            start,
            end,
            words,
            clip.get("hook") or "",
            framing,
            captions,
            info["has_audio"],
            focus=track,
            webcam_box=webcam_box,
        )
        thumb = media.make_thumbnail(out_path, min(1.2, max(0.1, (end - start) / 3)))
        spoken = " ".join(w["word"] for w in clip_words).strip()
        results.append({
            **clip,
            "index": index,
            "duration": round(end - start, 2),
            "url": media_url(out_path),
            "thumbnail": media_url(thumb) if thumb.exists() else "",
            "transcript": spoken[:1200],
            # Everything the editor needs to re-render this clip without
            # transcribing the whole source again.
            "edit_source": str(source_path),
            "orig_start": round(start, 3),
            "orig_end": round(end, 3),
            "words": clip_words,
            "focus": track or [],
            "webcam_box": list(webcam_box) if webcam_box else [],
            "framing": framing,
            "captions": captions,
            "has_audio": info["has_audio"],
            "hook": clip.get("hook") or "",
            "version": int(time.time() * 1000),
        })
        store.update_job(job_id, clips=results)
        progress(f"Rendered clip {index + 1} of {len(clips)}", base + 33 / len(clips))

    store.update_job(
        job_id,
        status="done",
        stage=f"Done — {len(results)} clips ready",
        progress=100,
        clips=results,
    )


def cleanup_job(job_id: str) -> None:
    import shutil

    for folder in (SOURCES_DIR / job_id, CLIPS_DIR / job_id):
        shutil.rmtree(folder, ignore_errors=True)


def queue_depth() -> int:
    return _jobs.qsize()


def worker_alive() -> bool:
    return bool(_worker and _worker.is_alive())
