from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from .config import ffmpeg_path, ffprobe_path, has_nvenc

ProgressFn = Callable[[str, float], None]


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)


def probe(path: Path) -> dict[str, Any]:
    result = run([
        ffprobe_path(), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ])
    if result.returncode != 0:
        raise RuntimeError(f"Could not read video file: {result.stderr.strip()[:300]}")
    return json.loads(result.stdout or "{}")


def video_info(path: Path) -> dict[str, Any]:
    data = probe(path)
    duration = float(data.get("format", {}).get("duration") or 0)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if video is None:
        raise RuntimeError("That file has no video track.")
    if duration <= 0:
        duration = float(video.get("duration") or 0)
    return {
        "duration": duration,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
        "fps": video.get("avg_frame_rate") or "30/1",
    }


BOT_CHECK_HINT = (
    "YouTube blocked the download with a bot check (\"Sign in to confirm you're not a bot\"). "
    "Open Settings → YouTube access, then either choose the browser you're signed in to YouTube with "
    "(Cookies from browser) or point at an exported cookies.txt file (Cookie file), and retry. "
    "A cookies.txt export also works when the browser is not installed on this machine."
)


def _cookie_store_unreadable(message: str) -> bool:
    """True when yt-dlp failed to reach the browser's cookie database itself.

    Chrome (and some Edge builds) lock or encrypt the cookie store (App-Bound
    Encryption), which has nothing to do with the video: a public video still
    downloads fine without cookies.
    """
    lowered = message.lower()
    return (
        (("could not copy" in lowered and "cookie" in lowered) or "could not read" in lowered or "could not find" in lowered and "cookies database" in lowered)
        or "failed to decrypt" in lowered
        or "app-bound" in lowered
        or ("could not find" in lowered and "cookies database" in lowered)
    )


def download(
    url: str,
    dest_dir: Path,
    on_progress: ProgressFn,
    settings: dict[str, Any] | None = None,
) -> tuple[Path, str]:
    import yt_dlp

    dest_dir.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(dest_dir / "source.%(ext)s")

    def hook(payload: dict[str, Any]) -> None:
        if payload.get("status") != "downloading":
            return
        total = payload.get("total_bytes") or payload.get("total_bytes_estimate") or 0
        done = payload.get("downloaded_bytes") or 0
        pct = (done / total * 100) if total else 0.0
        on_progress(f"Downloading video… {pct:.0f}%", 5 + pct * 0.25)

    opts: dict[str, Any] = {
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
        "outtmpl": out_tmpl,
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "progress_hooks": [hook],
    }

    settings = settings or {}
    browser = str(settings.get("cookies_from_browser") or "").strip()
    cookie_file = str(settings.get("cookies_file") or "").strip()
    if browser:
        # Accept "chrome", "firefox:default", "chrome:Profile 1", etc.
        opts["cookiesfrombrowser"] = tuple(part.strip() for part in browser.split(":") if part.strip())
    elif cookie_file:
        path = Path(cookie_file).expanduser()
        if not path.is_file():
            raise RuntimeError(
                f"Cookie file not found: {path}. Fix the path in Settings → YouTube access, "
                "or export a fresh cookies.txt from your browser."
            )
        opts["cookiefile"] = str(path)

    def extract(options: dict[str, Any]) -> dict[str, Any]:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            ydl.prepare_filename(info)
            return info

    try:
        try:
            info = extract(opts)
        except yt_dlp.utils.DownloadError as exc:
            # An unreadable browser cookie store must not fail the job: most
            # videos are public, so retry once without cookies.
            if "cookiesfrombrowser" in opts and _cookie_store_unreadable(str(exc)):
                on_progress("Browser cookies unavailable, downloading without them…", 5)
                info = extract({k: v for k, v in opts.items() if k != "cookiesfrombrowser"})
            else:
                raise
    except yt_dlp.utils.DownloadError as exc:
        message = str(exc)
        if "not a bot" in message or "Sign in to confirm" in message:
            raise RuntimeError(BOT_CHECK_HINT) from exc
        if "Could not copy" in message and "cookie" in message.lower():
            raise RuntimeError(
                "Could not read your browser's cookie store. Close that browser completely, then retry. "
                "If it still fails, the browser (Chrome/Edge 127+) encrypts cookies in a way yt-dlp cannot "
                "decrypt — export a cookies.txt file and set it under Settings → YouTube access → Cookie file."
            ) from exc
        if "Failed to decrypt" in message or "App-Bound" in message:
            raise RuntimeError(
                "This browser encrypts its cookies (App-Bound Encryption), so yt-dlp cannot read them. "
                "Export a cookies.txt file with a browser extension and set its path under "
                "Settings → YouTube access → Cookie file, or use a Firefox profile."
            ) from exc
        if "could not find" in message.lower() and "cookies database" in message.lower():
            raise RuntimeError(
                "No cookie database was found for that browser. Check the browser name in "
                "Settings → YouTube access, or use an exported cookies.txt file instead."
            ) from exc
        raise RuntimeError(message.strip()[:500] or "The video could not be downloaded.") from exc
    candidates = sorted(dest_dir.glob("source.*"))
    if not candidates:
        raise RuntimeError("Download finished but no video file was produced.")
    return candidates[0], str(info.get("title") or "")


def _escape_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{int(secs):02d}.{int(round((secs % 1) * 100)) % 100:02d}"


def _chunks(words: list[dict[str, Any]], max_words: int = 3, max_chars: int = 18) -> list[list[dict[str, Any]]]:
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for word in words:
        text = str(word.get("word", "")).strip()
        if not text:
            continue
        current_chars = sum(len(str(w["word"]).strip()) + 1 for w in current)
        gap = word["start"] - current[-1]["end"] if current else 0
        if current and (len(current) >= max_words or current_chars + len(text) > max_chars or gap > 0.7):
            chunks.append(current)
            current = []
        current.append(word)
    if current:
        chunks.append(current)
    return chunks


def build_ass(
    words: list[dict[str, Any]],
    clip_start: float,
    clip_end: float,
    hook: str,
    framing: str,
    captions: bool = True,
) -> str:
    duration = max(0.5, clip_end - clip_start)
    caption_margin = 380 if framing == "crop" else 430
    hook_margin = 220 if framing == "crop" else 330

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Arial Black,80,&H0000E5FF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,1,0,1,8,0,2,70,70,{caption_margin},1
Style: Hook,Arial Black,78,&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,10,3,8,90,90,{hook_margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines: list[str] = []
    if hook.strip():
        text = _escape_ass(hook.strip().upper())
        hook_end = min(3.6, duration)
        lines.append(f"Dialogue: 0,{_ts(0)},{_ts(hook_end)},Hook,,0,0,0,,{text}")

    if captions:
        visible = [
            w for w in words
            if w["end"] > clip_start and w["start"] < clip_end and str(w.get("word", "")).strip()
        ]
        chunks = _chunks(visible)
        cursor = 0.0
        for index, chunk in enumerate(chunks):
            # Word timings from Whisper can overlap in Hindi speech; keep the
            # lines strictly sequential so no caption is shown for a few frames.
            start = max(cursor, max(0.0, chunk[0]["start"] - clip_start))
            if start >= duration:
                break
            last_end = max(0.0, chunk[-1]["end"] - clip_start)
            next_start = (
                max(0.0, chunks[index + 1][0]["start"] - clip_start) if index + 1 < len(chunks) else duration
            )
            end = max(start + 0.4, last_end + 0.18)
            if next_start > start + 0.4:
                end = min(end, next_start)
            end = min(end, duration)
            if end <= start:
                continue
            cursor = end
            # Stretch or shrink the karaoke fill so it ends with the line, never
            # leaving words half-highlighted or fully coloured before they are said.
            spans = [max(4, int(round((word["end"] - word["start"]) * 100))) for word in chunk]
            scale = (end - start) * 100 / max(1, sum(spans))
            parts = []
            for word, cs in zip(chunk, spans):
                text = _escape_ass(str(word["word"]).strip().upper())
                parts.append(f"{{\\kf{max(4, int(round(cs * scale)))}}}{text} ")
            lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Caption,,0,0,0,,{''.join(parts).strip()}")

    return header + "\n".join(lines) + "\n"


def _crop_window(width: int, height: int) -> tuple[int, int]:
    """Largest 9:16 window that fits inside the source frame."""
    if width * 16 >= height * 9:
        crop_w, crop_h = int(round(height * 9 / 16)), height
    else:
        crop_w, crop_h = width, int(round(width * 16 / 9))
    crop_w = max(2, min(width, crop_w - crop_w % 2))
    crop_h = max(2, min(height, crop_h - crop_h % 2))
    return crop_w, crop_h


def _interp_expr(points: list[tuple[float, float]]) -> str:
    """Piecewise-linear x offset along one shot's speaker path."""
    if len(points) > 12:  # keep the expression small enough for ffmpeg
        stride = (len(points) - 1) / 11.0
        points = [points[int(round(i * stride))] for i in range(12)]

    expr = f"{points[-1][1]:.1f}"
    for (t0, v0), (t1, v1) in reversed(list(zip(points, points[1:]))):
        span = max(0.05, t1 - t0)
        expr = f"if(lt(t,{t1:.2f}),{v0:.1f}+({v1 - v0:.1f})*(t-{t0:.2f})/{span:.2f},{expr})"
    return expr


def _focus_expr(
    segments: list[tuple[float, float, list[tuple[float, float]]]],
    crop_w: int,
    limit: int,
) -> str:
    """Follow one face per shot, hard-cutting to the next face at shot borders.

    Each shot gets its own expression and the conditionals only hand over at the
    shot's end time, so the crop position jumps instantly instead of panning
    between two people across the frame.
    """
    if limit <= 0 or not segments:
        return "0"

    # Keep the expression within ffmpeg's nesting limits by merging the
    # shortest shots instead of dropping any, so the whole clip stays framed.
    shots = [(start, end, list(points)) for start, end, points in segments]
    while len(shots) > 12:
        shortest = min(range(len(shots)), key=lambda i: shots[i][1] - shots[i][0])
        if shortest == 0:
            _, end, points = shots[1]
            shots[1] = (shots[0][0], end, shots[0][2] + points)
            shots.pop(0)
        else:
            start, _, points = shots[shortest - 1]
            shots[shortest - 1] = (start, shots[shortest][1], points + shots[shortest][2])
            shots.pop(shortest)

    built: list[tuple[float, list[tuple[float, float]]]] = []
    for seg_start, seg_end, points in shots:
        offsets = [
            (t, min(max(center - crop_w / 2, 0), limit))
            for t, center in points
        ]
        if offsets[0][0] > seg_start + 0.01:
            offsets.insert(0, (max(0.0, seg_start), offsets[0][1]))
        built.append((seg_end, offsets))

    expr = _interp_expr(built[-1][1])
    for seg_end, offsets in reversed(built[:-1]):
        expr = f"if(lt(t,{max(0.0, seg_end):.2f}),{_interp_expr(offsets)},{expr})"
    return f"floor(clip({expr},0,{limit})/2)*2"


def render_clip(
    source: Path,
    out_path: Path,
    start: float,
    end: float,
    words: list[dict[str, Any]],
    hook: str,
    framing: str,
    captions: bool,
    has_audio: bool,
    focus: list[tuple[float, float, list[tuple[float, float]]]] | None = None,
    offset: float | None = None,
    gain: float = 1.0,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path = out_path.with_suffix(".ass")
    ass_path.write_text(
        build_ass(words, start, end, hook, framing, captions), encoding="utf-8"
    )

    duration = max(0.4, end - start)
    common = "[0:v]split=2[bgsrc][fgsrc];"
    if framing == "crop":
        info = video_info(source)
        crop_w, crop_h = _crop_window(info["width"], info["height"])
        limit = max(0, info["width"] - crop_w)
        if offset is not None and limit > 0:
            # Manual pan from the editor: a fraction of the available travel.
            x_expr = str(int(round(max(0.0, min(1.0, offset)) * limit)) // 2 * 2)
        elif focus and limit > 0:
            x_expr = f"'{_focus_expr(focus, crop_w, limit)}'"
        else:
            x_expr = str(limit // 2)
        y_expr = str(max(0, (info["height"] - crop_h) // 2))
        graph = (
            f"[0:v]crop={crop_w}:{crop_h}:{x_expr}:{y_expr},"
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1"
        )
    else:
        background = (
            "[bgsrc]scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,gblur=sigma=32,eq=brightness=-0.08:saturation=1.05[bg];"
        )
        foreground = "[fgsrc]scale=1080:1920:force_original_aspect_ratio=decrease,setsar=1[fgs];"
        graph = (
            f"{common}{background}{foreground}"
            "[bg][fgs]overlay=(W-w)/2:(H-h)/2"
        )

    graph += f",subtitles=filename={ass_path.name},format=yuv420p[v]"

    encoder = (
        ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"]
        if has_nvenc()
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]
    )
    cmd = [
        ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source.resolve()),
    ]
    if not has_audio:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
    audio_filter = "loudnorm=I=-16:TP=-1.5:LRA=11"
    if abs(gain - 1.0) > 0.001:
        audio_filter += f",volume={max(0.0, gain):.2f}"
    cmd += [
        "-filter_complex", graph,
        "-map", "[v]",
        "-map", "0:a" if has_audio else "1:a",
        "-af", audio_filter,
        *encoder,
        "-r", "30",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        out_path.name,
    ]
    result = run(cmd, cwd=out_path.parent)
    if result.returncode != 0:
        raise RuntimeError(f"Rendering failed: {result.stderr.strip()[-500:]}")


def make_thumbnail(clip_path: Path, at_seconds: float) -> Path:
    thumb = clip_path.with_suffix(".jpg")
    cmd = [
        ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{at_seconds:.3f}", "-i", str(clip_path.resolve()),
        "-frames:v", "1", "-vf", "scale=405:720", "-q:v", "4", str(thumb.resolve()),
    ]
    run(cmd)
    return thumb


def extract_poster(source: Path, at_seconds: float, out_path: Path) -> None:
    cmd = [
        ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{at_seconds:.3f}", "-i", str(source.resolve()),
        "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "5", str(out_path.resolve()),
    ]
    run(cmd)
