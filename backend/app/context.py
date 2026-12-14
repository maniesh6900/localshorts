"""Scene-context tagging with LFM3-Omni: a sensor, not an editor.

The clip-selection LLM only ever sees a transcript, so it cannot know that the
room was laughing, that a punchline got applause, or that a silent action beat
happened at all. This pass watches a window of the video *with* its soundtrack
and turns those moments into plain text tags:

    [14.0-26.0] (laughter)

Everything it produces is a hint in the prompt. Whisper still owns every cut
boundary and Ollama still owns which moments get cut, so a wrong or missing tag
can make the selection a little worse, never broken.

The model is optional: `settings["context_tagger"]` turns it on and the heavy
dependencies (torch, transformers) live in requirements-omni.txt.
Any failure here is reported as a log line, never raised into the job.
"""
from __future__ import annotations

import json
import math
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

from .config import ffmpeg_path

ProgressFn = Callable[[str, float], None]

DEFAULT_MODEL = "LiquidAI/LFM3-Omni-2B"

# Closed vocabulary on purpose: a 2B model invents new categories every run if
# it is allowed to, and the prompt only knows how to use these.
KINDS = (
    "laughter",
    "applause",
    "music",
    "silence",
    "action",
    "close-up",
    "wide",
    "screen-share",
    "text-on-screen",
)

# Seconds of source per model call. The model samples 2 fps and the processor is
# loaded with max_frames=192, so 90s (180 frames) stays inside one call.
WINDOW_SECONDS = 90.0
FRAME_FPS = 2.0
MAX_EVENTS_PER_WINDOW = 40
MAX_WINDOWS = 16
MIN_EVENT_SECONDS = 0.4

# Kinds that are a sound and nothing else. A 2B model, asked for a phrase, will
# happily invent the joke, the speaker or the cause, so the prompt asks for no
# detail at all and the parser enforces it.
BARE_KINDS = {"laughter", "applause"}

SYSTEM_PROMPT = (
    "You are a video logger for a short-form clip editor. You watch a window of a "
    "video together with its soundtrack and report what happens as JSON. You never "
    "choose what to clip, never write titles or captions, and never transcribe "
    "dialogue. You always answer with JSON."
)


def _user_prompt(length: float) -> str:
    kinds = ", ".join(KINDS)
    return f"""Watch this {length:.0f}-second window and list what happens in it.

Report only these kinds: {kinds}.
- laughter: the room or audience laughing
- applause: clapping, cheering, celebration
- music: background music with no speech over it
- silence: no speech and no other event
- action: visible physical action, gameplay event, sport or movement
- close-up: one or two people filling the frame, faces visible
- wide: people small in frame, environment or establishing shot
- screen-share: a screen, slide, game view or document filling the frame
- text-on-screen: captions or large text overlays

Times are seconds from the START of this window, between 0 and {length:.1f}.
Give "kind" for every event. "detail" is a short phrase (max 12 words) and is
allowed only for action, close-up, wide and screen-share; for every other kind
it is an empty string. Laughter and applause are the sound itself: say nothing
about who laughed, what they laughed at, why they clapped, or what else was
happening.

Report only what you can actually see or hear in this window. Do not invent
people, jokes, punchlines, causes or reactions, and do not describe the speech.

Reply with JSON only:
{{"events": [{{"start": 0.0, "end": 5.0, "kind": "laughter", "detail": "", "confidence": 0.9}}]}}"""


def model_name(settings: dict[str, Any] | None = None) -> str:
    return str((settings or {}).get("context_model") or DEFAULT_MODEL).strip() or DEFAULT_MODEL


def enabled(settings: dict[str, Any] | None = None) -> bool:
    return bool((settings or {}).get("context_tagger"))


def event_line(event: dict[str, Any]) -> str:
    """The one-line tag the clip LLM reads, in the transcript's own format."""
    detail = " ".join(str(event.get("detail") or "").split())[:120]
    kind = str(event.get("kind") or "").strip()
    suffix = f" ({detail})" if detail else ""
    return f"[{event['start']:.1f}-{event['end']:.1f}] ({kind}){suffix}"


def windows(duration: float, max_windows: int = MAX_WINDOWS) -> list[tuple[float, float]]:
    """The slices of the timeline to send to the model.

    A long video gets evenly spaced windows rather than a prefix: the tags are
    hints, so a stretch without tags degrades to exactly today's behaviour,
    while skipping the back half of an hour-long video would hide every
    moment there. Every window still has a fixed length, because the model's
    frame range is capped.
    """
    if duration <= 0:
        return []
    max_windows = max(1, int(max_windows or MAX_WINDOWS))
    full = int(math.ceil(duration / WINDOW_SECONDS))
    if full <= max_windows:
        return [
            (round(index * WINDOW_SECONDS, 3), round(min(duration, (index + 1) * WINDOW_SECONDS), 3))
            for index in range(full)
        ]
    step = duration / max_windows
    return [
        (round(index * step, 3), round(min(duration, index * step + WINDOW_SECONDS), 3))
        for index in range(max_windows)
    ]


def parse(text: str, length: float) -> list[dict[str, Any]]:
    """Validate one model reply into events with times relative to the window."""
    body: Any = None
    text = (text or "").strip()
    try:
        body = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                body = json.loads(match.group(0))
            except json.JSONDecodeError:
                body = None
    if isinstance(body, dict):
        raw = body.get("events") or body.get("tags") or []
    elif isinstance(body, list):
        raw = body
    else:
        raw = []
    if not raw:
        # A reply cut off by the token limit loses its closing brackets, and a
        # chatty one wraps the array in prose. Every complete event object is
        # still standing on its own, so keep those instead of the whole window.
        for chunk in re.findall(r"\{[^{}]*\}", text):
            try:
                item = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict) and ("kind" in item or "type" in item):
                raw.append(item)

    events: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or item.get("type") or "").strip().lower().replace("_", "-")
        if kind not in KINDS:
            continue
        try:
            start = float(item.get("start"))
            end = float(item.get("end", start))
        except (TypeError, ValueError):
            continue
        start = max(0.0, min(start, length))
        end = max(start, min(end, length))
        if end - start < MIN_EVENT_SECONDS:
            continue
        try:
            confidence = max(0.0, min(1.0, float(item.get("confidence", 0.8))))
        except (TypeError, ValueError):
            confidence = 0.8
        detail = " ".join(str(item.get("detail") or "").split())[:120]
        if kind in BARE_KINDS:
            # The instruction is only a hint to the model; this is the guarantee.
            detail = ""
        events.append(
            {
                "start": round(start, 3),
                "end": round(end, 3),
                "kind": kind,
                "detail": detail,
                "confidence": round(confidence, 2),
            }
        )
        if len(events) >= MAX_EVENTS_PER_WINDOW:
            break
    events.sort(key=lambda e: e["start"])
    return events


# One loaded model per process: reloading a 2B checkpoint per window would cost
# far more than the inference itself.
_cache: dict[str, Any] = {}
_load_lock = threading.Lock()


def _load(model_id: str) -> tuple[Any, Any]:
    with _load_lock:
        if model_id in _cache:
            return _cache[model_id]
        import torch
        from transformers import AutoModelForMultimodalLM, AutoProcessor

        device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.bfloat16 if device == "cuda" else torch.float32
        processor = AutoProcessor.from_pretrained(
            model_id, trust_remote_code=True, max_frames=192
        )
        model = AutoModelForMultimodalLM.from_pretrained(
            model_id, dtype=dtype, device_map=device, trust_remote_code=True
        ).eval()
        _cache[model_id] = (model, processor)
        return _cache[model_id]


def _cut_window(source: Path, start: float, end: float, folder: Path, audio_path: Path | None) -> list[Any]:
    """Cut one window into JPEG frames (and a WAV) with ffmpeg.

    Frames are handed to the processor instead of a video file because decoding
    a file needs torchcodec with FFmpeg's shared libraries, which the usual
    Windows ffmpeg builds do not ship. The frames are scaled down (the vision
    encoder does not need 1080p), sampled at the model's own 2 fps, and the
    soundtrack goes to a 16 kHz mono WAV for the same reason. Seeking before
    the input gives sample-accurate cuts, unlike stream copy.
    """
    from .media import run

    duration = max(0.1, end - start)
    pattern = folder / "f_%04d.jpg"
    cmd = [
        ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source),
        "-map", "0:v:0",
        "-vf", f"scale=448:-2,fps={FRAME_FPS:g}",
        "-q:v", "4",
        str(pattern),
    ]
    if audio_path is not None:
        cmd += [
            "-map", "0:a:0", "-vn",
            "-c:a", "pcm_s16le", "-ar", "16000", "-ac", "1",
            str(audio_path),
        ]
    result = run(cmd)
    if result.returncode != 0:
        raise RuntimeError(f"Could not cut a window for tagging: {result.stderr.strip()[-200:]}")

    frames = sorted(folder.glob("f_*.jpg"))
    if not frames:
        raise RuntimeError("Could not cut frames for tagging.")
    if audio_path is not None and (not audio_path.exists() or audio_path.stat().st_size == 0):
        raise RuntimeError("Could not cut the window soundtrack for tagging.")

    from PIL import Image

    return [Image.open(frame).convert("RGB") for frame in frames]


def _describe(
    model: Any,
    processor: Any,
    frames: list[Any],
    audio_path: Path | None,
    length: float,
) -> str:
    import torch

    content: list[dict[str, Any]] = [{"type": "video", "video": frames}]
    if audio_path is not None:
        # The soundtrack has to follow its video: use_audio_in_video pairs each
        # video with the first audio clip behind it.
        content.append({"type": "audio", "audio": str(audio_path)})
    content.append({"type": "text", "text": _user_prompt(length)})
    conversation = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": content},
    ]
    inputs = processor.apply_chat_template(
        conversation,
        add_generation_prompt=True,
        tokenize=True,
        return_dict=True,
        return_tensors="pt",
        processor_kwargs={
            "use_audio_in_video": audio_path is not None,
            "fps": FRAME_FPS,
            # Decoded frames carry no clock, so the prompt's timestamps need it.
            "video_metadata": [{"fps": FRAME_FPS, "total_num_frames": len(frames)}],
        },
    ).to(model.device)
    with torch.inference_mode():
        out = model.generate(**inputs, max_new_tokens=1024, generation_mode="text")
    prompt_len = inputs["input_ids"].shape[1]
    return processor.decode(out.sequences[0, prompt_len:], skip_special_tokens=True)


def _short(message: str, limit: int = 180) -> str:
    return " ".join(str(message).split())[:limit]


def tag_scenes(
    source: Path,
    duration: float,
    settings: dict[str, Any] | None = None,
    on_progress: ProgressFn | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Tag the scenes of `source` with wall-clock times, or explain why not.

    Returns (events, message) where `message` is a log line for the job. It
    never raises: tagging is a hint, so a missing dependency, a broken GPU or a
    model that answers nonsense must leave the job on the path it took before.
    """
    settings = settings or {}
    source = Path(source)
    plan = windows(duration, int(settings.get("context_max_windows") or MAX_WINDOWS))
    if not plan:
        return [], "Scene tagging skipped: the video has no length."

    from .media import video_info

    try:
        has_audio = bool(video_info(source).get("has_audio"))
    except Exception:  # noqa: BLE001 - a bad probe just means video-only tagging
        has_audio = True

    model_id = model_name(settings)
    try:
        model, processor = _load(model_id)
    except Exception as exc:  # noqa: BLE001 - the tagger is optional
        return [], (
            f"Scene tagging unavailable ({model_id}: {_short(exc)}). "
            "Install backend/requirements-omni.txt to enable it."
        )

    events: list[dict[str, Any]] = []
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="localshorts-tags-") as folder:
        for index, (start, end) in enumerate(plan):
            if on_progress:
                on_progress(
                    f"Tagging scenes ({index + 1}/{len(plan)})…",
                    (index / len(plan)) * 100,
                )
            window = Path(folder) / f"window_{index:03d}"
            window.mkdir()
            audio_path = window / "audio.wav" if has_audio else None
            try:
                frames = _cut_window(source, start, end, window, audio_path)
                reply = _describe(model, processor, frames, audio_path, end - start)
                found = parse(reply, end - start)
            except Exception as exc:  # noqa: BLE001 - one bad window is not fatal
                failures.append(f"window {index + 1}: {_short(exc, 120)}")
                continue
            for event in found:
                events.append(
                    {
                        **event,
                        "start": round(start + event["start"], 3),
                        "end": round(min(duration, start + event["end"]), 3),
                    }
                )

    if on_progress:
        on_progress("Scene tagging done", 100)

    if not events:
        detail = f" ({'; '.join(failures[:2])})" if failures else ""
        return [], f"Scene tagging found nothing to report{detail}."

    events.sort(key=lambda e: e["start"])
    counts: dict[str, int] = {}
    for event in events:
        counts[event["kind"]] = counts.get(event["kind"], 0) + 1
    summary = ", ".join(f"{count} {kind}" for kind, count in sorted(counts.items()))
    message = f"Tagged {len(events)} scene events with {model_id} ({summary})."
    if failures:
        message += f" {len(failures)} window(s) failed: {'; '.join(failures[:2])}."
    return events, message
