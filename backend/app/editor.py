"""Re-render one finished clip with edits from the browser editor.

Clips are rendered by the pipeline with everything needed to rebuild them
stored on the clip itself (word timings, speaker track, source path), so an
edit never re-transcribes or re-detects faces.
"""
from __future__ import annotations

import os
import queue
import threading
import time
from pathlib import Path
from typing import Any

from . import focus, media, store
from .config import CLIPS_DIR, load_settings, media_url
from .hinglish import romanize_transcript
from .transcribe import transcribe


class EditorError(Exception):
    """Bad edit request; the message is safe to show to the user."""


_queue: queue.Queue[tuple[str, str, int, dict[str, Any]]] = queue.Queue()
_worker: threading.Thread | None = None
_lock = threading.Lock()


def start_worker() -> None:
    global _worker
    if _worker and _worker.is_alive():
        return
    _worker = threading.Thread(target=_loop, name="edit-worker", daemon=True)
    _worker.start()


def _loop() -> None:
    while True:
        kind, job_id, index, edits = _queue.get()
        try:
            if kind == "import":
                _finish_import(job_id, index)
            else:
                _render(job_id, index, edits)
        except Exception as exc:  # noqa: BLE001 - report failures on the clip
            _patch(
                job_id,
                index,
                rendering=False,
                render_progress=100,
                render_stage="Subtitles failed" if kind == "import" else "Edit failed",
                render_error=str(exc)[:500]
                or ("Adding subtitles failed." if kind == "import" else "Re-rendering failed."),
            )
        finally:
            _queue.task_done()


def _patch(job_id: str, index: int, **fields: Any) -> dict[str, Any] | None:
    with _lock:
        job = store.get_job(job_id)
        if not job:
            return None
        clips = list(job.get("clips") or [])
        target = next((c for c in clips if int(c.get("index", -1)) == index), None)
        if target is None:
            return None
        target.update(fields)
        store.update_job(job_id, clips=clips)
        return target


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def prepare(job: dict[str, Any], index: int, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate an edit against the clip's original cut and fill the gaps."""
    clip = next((c for c in job.get("clips") or [] if int(c.get("index", -1)) == index), None)
    if clip is None:
        raise EditorError("That clip is not part of this project any more.")
    if not clip.get("edit_source") or "words" not in clip:
        raise EditorError(
            "This clip was rendered before the editor existed. Re-run the project once, then edit the new clips."
        )
    source = Path(str(clip["edit_source"]))
    if not source.exists():
        raise EditorError("The source video for this clip is missing from disk.")

    low = float(clip.get("orig_start", clip.get("start", 0)))
    high = float(clip.get("orig_end", clip.get("end", low + 3)))
    if high - low < 3:
        raise EditorError("This clip is too short to trim.")

    try:
        start = float(payload.get("start", clip.get("start", low)))
        end = float(payload.get("end", clip.get("end", high)))
    except (TypeError, ValueError) as exc:
        raise EditorError("Trim points must be numbers.") from exc

    start = _clamp(start, low, high - 3)
    end = _clamp(end, start + 3, high)
    if end - start < 3:
        raise EditorError("Keep at least 3 seconds of clip.")

    framing = payload.get("framing", clip.get("framing", "blur"))
    if framing not in ("blur", "crop", "gaming"):
        framing = "blur"
    captions = bool(payload.get("captions", clip.get("captions", True)))
    hook = str(payload.get("hook", clip.get("hook", "")) or "").strip()[:90]

    raw_offset = payload.get("offset")
    offset = None if raw_offset is None else _clamp(float(raw_offset), 0.0, 1.0)
    try:
        volume = _clamp(float(payload.get("volume", 1.0)), 0.0, 2.0)
    except (TypeError, ValueError) as exc:
        raise EditorError("Volume must be a number.") from exc

    # A manual webcam position/size fixes streams where detection framed the
    # wrong part of the gameplay. Explicit null puts it back on auto.
    raw_override = payload.get("webcam_override", clip.get("webcam_override"))
    webcam_override = None
    if isinstance(raw_override, dict):
        try:
            wx = float(raw_override.get("x", 0.5))
            wy = float(raw_override.get("y", 0.5))
            size = float(raw_override.get("size", focus.WEBCAM_SIZE_DEFAULT))
        except (TypeError, ValueError) as exc:
            raise EditorError("Webcam position and zoom must be numbers.") from exc
        webcam_override = {
            "x": round(_clamp(wx, 0.0, 1.0), 3),
            "y": round(_clamp(wy, 0.0, 1.0), 3),
            "size": round(_clamp(size, focus.WEBCAM_SIZE_MIN, focus.WEBCAM_SIZE_MAX), 3),
        }

    edits = {
        "start": round(start, 3),
        "end": round(end, 3),
        "framing": framing,
        "captions": captions,
        "hook": hook,
        "offset": offset,
        "volume": round(volume, 2),
        "webcam_override": webcam_override,
    }
    return clip, edits


def enqueue(job: dict[str, Any], index: int, payload: dict[str, Any]) -> dict[str, Any]:
    clip, edits = prepare(job, index, payload)
    start_worker()
    _patch(
        job["id"],
        index,
        rendering=True,
        render_progress=8,
        render_stage="Queued for re-render",
        render_error="",
        pending_edit=edits,
    )
    _queue.put(("render", job["id"], index, edits))
    return _patch(job["id"], index, **{}) or clip


def enqueue_import(job_id: str, index: int) -> None:
    """Finish an imported export in the background, like the pipeline would."""
    start_worker()
    _queue.put(("import", job_id, index, {}))


def _finish_import(job_id: str, index: int) -> None:
    """Transcribe an exported clip and re-render it with the project's look.

    The export is only a working file: it becomes the clip's source, and the
    final clip gets the same burnt-in captions and blur/crop framing as the
    clips the pipeline rendered.
    """
    job = store.get_job(job_id)
    if not job:
        return
    clip = next((c for c in job.get("clips") or [] if int(c.get("index", -1)) == index), None)
    if not clip or not clip.get("edit_source"):
        return

    source = Path(str(clip["edit_source"]))
    if not source.exists():
        raise RuntimeError("The exported file is missing from disk.")

    out_path = CLIPS_DIR / job_id / f"clip_{index + 1:02d}.mp4"
    temp_path = out_path.with_name(f"{out_path.stem}.import.mp4")
    options = job.get("options") or {}
    settings = load_settings()
    framing = clip.get("framing") if clip.get("framing") in ("blur", "crop", "gaming") else "blur"
    captions = bool(clip.get("captions", options.get("captions", True)))
    info = media.video_info(source)
    duration = float(info["duration"])

    _patch(
        job_id,
        index,
        rendering=True,
        render_progress=5,
        render_stage="Transcribing the exported clip…",
        render_error="",
    )
    try:
        transcript = transcribe(
            source,
            settings["whisper_model"],
            settings["whisper_device"],
            options.get("language") or settings.get("language") or "auto",
            lambda stage, pct: _patch(
                job_id,
                index,
                render_stage=stage,
                render_progress=5 + max(0.0, min(100.0, pct)) * 0.45,
            ),
        )
        romanize_transcript(transcript)
        words = transcript["words"]
    except RuntimeError:
        # No speech (or an unreadable track): keep the clip, just without captions.
        words = []

    track = None
    webcam_box = None
    if framing == "crop":
        _patch(job_id, index, render_stage="Finding the speaker…", render_progress=55)
        track = focus.speaker_path(source, 0.0, duration)
    elif framing == "gaming":
        _patch(job_id, index, render_stage="Finding the webcam…", render_progress=55)
        webcam_box = focus.webcam_box(source, 0.0, duration)

    _patch(job_id, index, render_stage="Rendering with subtitles…", render_progress=70)
    media.render_clip(
        source,
        temp_path,
        0.0,
        duration,
        words,
        "",
        framing,
        captions,
        bool(info["has_audio"]),
        focus=track,
        webcam_box=webcam_box,
    )
    os.replace(temp_path, out_path)
    thumb = media.make_thumbnail(out_path, min(1.2, max(0.1, duration / 3)))
    version = int(time.time() * 1000)
    spoken = " ".join(str(w.get("word", "")) for w in words).strip()
    _patch(
        job_id,
        index,
        start=0.0,
        end=round(duration, 3),
        duration=round(duration, 2),
        url=f"{media_url(out_path)}?v={version}",
        thumbnail=f"{media_url(thumb)}?v={version}" if thumb.exists() else clip.get("thumbnail", ""),
        words=words,
        focus=track or [],
        transcript=spoken[:1200],
        has_audio=bool(info["has_audio"]),
        version=version,
        rendering=False,
        render_progress=100,
        render_stage="Done",
        render_error="",
    )
    store.append_log(
        job_id,
        "Added subtitles and layout to the edited clip."
        if words
        else "Added layout to the edited clip (no speech found for subtitles).",
    )


def _render(job_id: str, index: int, edits: dict[str, Any]) -> None:
    job = store.get_job(job_id)
    if not job:
        return
    clip = next((c for c in job.get("clips") or [] if int(c.get("index", -1)) == index), None)
    if not clip:
        return

    source = Path(str(clip["edit_source"]))
    out_path = CLIPS_DIR / job_id / f"clip_{index + 1:02d}.mp4"
    temp_path = out_path.with_name(f"{out_path.stem}.edit.mp4")
    track = clip.get("focus") or None
    webcam_box = clip.get("webcam_box") or None
    webcam_region = None
    override = edits.get("webcam_override")
    if edits["framing"] == "gaming":
        if override:
            # Manual position/zoom: skip detection entirely.
            info = media.video_info(source)
            webcam_region = focus.manual_webcam_region(
                info["width"],
                info["height"],
                override["x"],
                override["y"],
                override["size"],
            )
        else:
            # Recompute for the edited range (or when switching templates).
            webcam_box = focus.webcam_box(source, float(edits["start"]), float(edits["end"]))

    _patch(job_id, index, render_stage="Rendering edited clip…", render_progress=35)
    media.render_clip(
        source,
        temp_path,
        edits["start"],
        edits["end"],
        clip.get("words") or [],
        edits["hook"],
        edits["framing"],
        edits["captions"],
        bool(clip.get("has_audio", True)),
        focus=track,
        offset=edits["offset"],
        gain=edits["volume"],
        webcam_box=webcam_box,
        webcam_region=webcam_region,
    )
    os.replace(temp_path, out_path)
    thumb = media.make_thumbnail(out_path, min(1.2, max(0.1, (edits["end"] - edits["start"]) / 3)))
    version = int(time.time() * 1000)
    _patch(
        job_id,
        index,
        **edits,
        duration=round(edits["end"] - edits["start"], 2),
        url=f"{media_url(out_path)}?v={version}",
        thumbnail=f"{media_url(thumb)}?v={version}" if thumb.exists() else clip.get("thumbnail", ""),
        words=[
            w for w in clip.get("words") or []
            if float(w.get("end", 0)) > edits["start"] and float(w.get("start", 0)) < edits["end"]
        ],
        version=version,
        rendering=False,
        render_progress=100,
        render_stage="Done",
        render_error="",
        pending_edit=None,
    )
