from __future__ import annotations

import glob
import os
import subprocess
import sys
import sysconfig
import threading
from pathlib import Path
from typing import Any, Callable

from .config import ffmpeg_path

_model_lock = threading.Lock()
_models: dict[tuple[str, str], Any] = {}
_cuda_broken = False
_dll_handles: list[Any] = []


def _enable_cuda_dlls() -> None:
    """Expose pip-installed cuBLAS/cuDNN DLLs so Whisper can use the GPU on Windows."""
    if _dll_handles or not sys.platform.startswith("win"):
        return
    pattern = os.path.join(sysconfig.get_paths()["purelib"], "nvidia", "*", "bin")
    for folder in sorted(glob.glob(pattern)):
        try:
            _dll_handles.append(os.add_dll_directory(folder))
        except OSError:
            continue
        os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")


def _load(model_size: str, device_pref: str, on_progress: Callable[[str], None]) -> tuple[Any, str]:
    _enable_cuda_dlls()
    from faster_whisper import WhisperModel

    global _cuda_broken

    if device_pref == "cuda":
        attempts = [("cuda", "float16")]
    elif device_pref == "cpu":
        attempts = [("cpu", "int8")]
    elif _cuda_broken:
        attempts = [("cpu", "int8")]
    else:
        attempts = [("cuda", "float16"), ("cpu", "int8")]

    last_error: Exception | None = None
    for device, compute in attempts:
        key = (model_size, device)
        with _model_lock:
            if key in _models:
                return _models[key], device
        try:
            on_progress(
                f"Loading Whisper '{model_size}' on {device.upper()}"
                + (" (first run downloads the model)" if model_size not in ("tiny", "base") else "")
            )
            model = WhisperModel(model_size, device=device, compute_type=compute)
            with _model_lock:
                _models[key] = model
            return model, device
        except Exception as exc:  # noqa: BLE001 - try the next device
            last_error = exc
            if device == "cuda":
                _cuda_broken = True
            continue
    raise RuntimeError(f"Could not load Whisper model '{model_size}': {last_error}")


def decode_audio(path: Path) -> tuple[Any, float]:
    """Decode to 16 kHz mono float32 with FFmpeg.

    Doing this ourselves keeps faster-whisper's PyAV decoder out of the picture,
    which makes every format FFmpeg understands (MKV, WebM, MOV, odd audio codecs)
    work the same way.
    """
    import numpy as np

    result = subprocess.run(
        [
            ffmpeg_path(), "-v", "error", "-i", str(path), "-vn",
            "-ac", "1", "-ar", "16000", "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1",
        ],
        capture_output=True,
    )
    if result.returncode != 0 or not result.stdout:
        error = result.stderr.decode("utf-8", "replace").strip()[-300:]
        raise RuntimeError(f"Could not read the audio track: {error or 'no audio data'}")
    audio = np.frombuffer(result.stdout, dtype=np.float32)
    return audio, len(audio) / 16000


def _run_model(
    model: Any,
    audio: Any,
    lang: str | None,
    total: float,
    on_progress: Callable[[str, float], None],
) -> dict[str, Any]:
    segments_iter, info = model.transcribe(
        audio,
        language=lang,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 400},
        beam_size=5,
    )
    words: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []
    for segment in segments_iter:
        text = (segment.text or "").strip()
        if not text:
            continue
        segments.append({"start": float(segment.start), "end": float(segment.end), "text": text})
        for word in segment.words or []:
            token = (word.word or "").strip()
            if token:
                words.append({"start": float(word.start), "end": float(word.end), "word": token})
        if total:
            pct = min(100.0, float(segment.end) / total * 100)
            on_progress(f"Transcribing audio… {pct:.0f}%", 26 + pct * 0.29)
    return {"info": info, "words": words, "segments": segments}


def _looks_like_cuda_failure(message: str) -> bool:
    lowered = message.lower()
    return any(token in lowered for token in ("cublas", "cudnn", "cuda", "nvcuda"))


def transcribe(
    path: Path,
    model_size: str,
    device_pref: str,
    language: str,
    on_progress: Callable[[str, float], None],
) -> dict[str, Any]:
    global _cuda_broken

    model, device = _load(model_size, device_pref, lambda msg: on_progress(msg, 22))
    on_progress("Reading audio track…", 24)
    audio, audio_duration = decode_audio(path)

    lang = None if language in ("", "auto") else language
    try:
        result = _run_model(model, audio, lang, audio_duration, on_progress)
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        if device == "cuda" and _looks_like_cuda_failure(message):
            # GPU libraries are missing or broken: continue on CPU without failing the job.
            _cuda_broken = True
            on_progress("GPU unavailable, falling back to CPU…", 26)
            model, device = _load(model_size, "cpu", lambda msg: on_progress(msg, 26))
            result = _run_model(model, audio, lang, audio_duration, on_progress)
        else:
            raise RuntimeError(f"Transcription failed: {message}") from exc

    info = result["info"]
    if not result["words"]:
        raise RuntimeError(
            "No speech was found in this video. Clip detection needs audio with speech."
        )
    duration = float(getattr(info, "duration", 0) or audio_duration or 0)
    return {
        "language": getattr(info, "language", "unknown"),
        "duration": duration,
        "device": device,
        "words": result["words"],
        "segments": result["segments"],
    }
