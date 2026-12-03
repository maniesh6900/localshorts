from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

Samples = list[tuple[float, int]]

# One continuous shot: (start, end, [(clip_time, face_centre_x), …]).
# The framing follows the face smoothly inside a shot and jumps straight to the
# next face at a shot boundary, so the camera never pans across the room.
Segment = tuple[float, float, list[tuple[float, float]]]

# A detected face that moves further than this fraction of the analysis width
# between samples is treated as a different person → hard cut, not a pan.
CUT_JUMP = 0.15
MIN_SHOT_SECONDS = 1.2

# Detection/search tuning. Face tracking used to seek and scan the full frame for
# every sample; a clip is now read sequentially, most samples only look at a
# small window around the last known face, and the time range is split across
# worker threads.
FULL_DETECT_EVERY = 5.0  # seconds between full-frame scans while tracking
ROI_PAD = 0.75  # expand the tracked box by this fraction before searching
MAX_WORKERS = 4

_thread_state = threading.local()


def _cascade():
    import cv2

    cascade = getattr(_thread_state, "cascade", None)
    if cascade is None:
        path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        cascade = cv2.CascadeClassifier(str(path))
        _thread_state.cascade = cascade
    return cascade


def _detect_full(cascade, gray, min_face: int) -> list[tuple[int, int, int, int]]:
    boxes = cascade.detectMultiScale(gray, 1.15, 5, minSize=(min_face, min_face))
    return [tuple(int(v) for v in box) for box in boxes]


def _detect_roi(
    cascade,
    gray,
    box: tuple[int, int, int, int],
    small_w: int,
    small_h: int,
    min_face: int,
) -> list[tuple[int, int, int, int]]:
    """Search only a padded window around the tracked box.

    A face moves a few percent per sample, so searching a window that is ~3.5x
    the box area is far cheaper than scanning the whole frame and still keeps
    the face in view.
    """
    x, y, w, h = box
    pad_x, pad_y = int(w * ROI_PAD), int(h * ROI_PAD)
    x0, y0 = max(0, x - pad_x), max(0, y - pad_y)
    x1, y1 = min(small_w, x + w + pad_x), min(small_h, y + h + pad_y)
    roi = gray[y0:y1, x0:x1]
    if roi.size == 0:
        return []
    min_size = max(16, int(min_face * 0.7))
    boxes = cascade.detectMultiScale(roi, 1.1, 4, minSize=(min_size, min_size))
    return [
        (int(bx + x0), int(by + y0), int(bw), int(bh))
        for bx, by, bw, bh in boxes
    ]


def _track_range(
    source: Path,
    start: float,
    end: float,
    samples_per_sec: float,
    analyze_width: int,
    geometry: tuple[int, int, float],
) -> list[tuple[float, float, float]]:
    """Track faces over one time range: [(abs_time, centre_x or nan, motion), …]."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return []

    width, height, fps = geometry
    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        cap.release()
        return []

    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000.0)
        scale = min(1.0, analyze_width / float(width))
        small_w, small_h = max(1, int(width * scale)), max(1, int(height * scale))
        min_face = max(24, int(small_h * 0.06))
        cascade = _cascade()

        step_frames = max(1, int(round(fps / samples_per_sec)))
        step = step_frames / fps

        samples: list[tuple[float, float, float]] = []
        prev_gray = None
        prev_box: tuple[int, int, int, int] | None = None
        stick_center: float | None = None
        last_center: float | None = None
        last_full = float("-inf")
        missing = 0
        t = start

        while t < end:
            for _ in range(step_frames - 1):
                if not cap.grab():
                    break
            ok, frame = cap.read()
            if not ok:
                break

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if scale < 1.0:
                gray = cv2.resize(gray, (small_w, small_h), interpolation=cv2.INTER_AREA)
            gray = cv2.equalizeHist(gray)

            faces: list[tuple[int, int, int, int]] = []
            full_due = t - last_full >= FULL_DETECT_EVERY
            if prev_box is not None and not full_due:
                faces = _detect_roi(cascade, gray, prev_box, small_w, small_h, min_face)
            if not faces and (prev_box is not None or missing < 2 or full_due):
                faces = _detect_full(cascade, gray, min_face)
                last_full = t
            missing = 0 if faces else missing + 1

            choice = None
            choice_score = -1.0
            choice_box = None
            stick_radius = small_w * 0.08
            for x, y, w, h in faces:
                motion = 0.0
                if prev_gray is not None and prev_box is not None:
                    px, py, pw, ph = prev_box
                    y0, y1 = y + int(h * 0.55), y + h
                    x0, x1 = x + int(w * 0.2), x + int(w * 0.8)
                    py0, py1 = py + int(ph * 0.55), py + ph
                    px0, px1 = px + int(pw * 0.2), px + int(pw * 0.8)
                    cur = gray[y0:y1, x0:x1]
                    old = prev_gray[py0:py1, px0:px1]
                    if cur.size and cur.shape == old.shape:
                        motion = float(np.abs(cur.astype("int16") - old.astype("int16")).mean())
                # Favour the face that is moving its mouth, then the bigger one.
                score = motion + w * h / float(small_w * small_h) * 4.0
                # Stick with the face we were already framing unless someone
                # else is clearly more active, so the shot doesn't flicker.
                if stick_center is not None:
                    gap = abs((x + w / 2) - stick_center)
                    if gap < stick_radius:
                        score = score * 1.5 + 0.5
                if score > choice_score:
                    choice, choice_score, choice_box = (x + w / 2, motion), score, (x, y, w, h)

            if choice is not None:
                last_center = choice[0]
                stick_center = choice[0]
                prev_box = choice_box
                samples.append((t, choice[0], choice[1]))
            else:
                # Keep the last known spot for a couple of misses, then let go.
                if prev_box is not None and missing > 2:
                    prev_box = None
                    stick_center = None
                samples.append((t, last_center if last_center is not None else float("nan"), 0.0))

            prev_gray = gray
            t += step
    finally:
        cap.release()

    return samples


def _cut_segments(samples: list[tuple[float, float]], width: int) -> list[Segment]:
    """Split tracked centres into shots, breaking where the face jumps.

    A jump means the tracker locked onto a different person, so the framing
    should cut there rather than glide across the frame. Shots shorter than
    `MIN_SHOT_SECONDS` are folded into a neighbour to avoid machine-gun cuts.
    """
    jump = max(24.0, width * CUT_JUMP)
    shots: list[dict] = []
    for t, center in samples:
        if shots and abs(center - shots[-1]["points"][-1][1]) <= jump:
            shots[-1]["points"].append((t, center))
        else:
            if shots:
                shots[-1]["end"] = t
            shots.append({"start": t, "end": t, "points": [(t, center)]})
    if shots:
        shots[-1]["end"] = max(shots[-1]["end"], samples[-1][0])

    while len(shots) > 1:
        shortest = min(range(len(shots)), key=lambda i: shots[i]["end"] - shots[i]["start"])
        if shots[shortest]["end"] - shots[shortest]["start"] >= MIN_SHOT_SECONDS:
            break
        if shortest == 0:
            nxt = shots[1]
            nxt["start"] = shots[0]["start"]
            shots.pop(0)
        else:
            shots[shortest - 1]["end"] = shots[shortest]["end"]
            shots.pop(shortest)

    # Dropping a short blip can leave two shots of the same face side by side.
    merged: list[dict] = []
    for shot in shots:
        if merged and abs(shot["points"][0][1] - merged[-1]["points"][-1][1]) <= jump / 2:
            merged[-1]["end"] = shot["end"]
            merged[-1]["points"].extend(shot["points"])
        else:
            merged.append(shot)

    return [(s["start"], s["end"], s["points"]) for s in merged]


def speaker_path(
    source: Path,
    start: float,
    end: float,
    samples_per_sec: float = 2.0,
    analyze_width: int = 720,
) -> list[Segment] | None:
    """Track the person talking and return one framing segment per shot.

    Each segment is (start, end, [(clip_time, face_centre_x), …]) with times
    relative to the clip start and x in source pixels. Inside a shot the crop
    follows the face; between shots it hard-cuts to the new face.

    Returns None when no face is found well enough, so the caller can fall back
    to a centre crop.
    """
    try:
        import cv2
    except ImportError:
        return None

    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        cap.release()
        return None
    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    finally:
        cap.release()
    if width <= 0 or height <= 0 or end <= start:
        return None
    if not (1.0 <= fps <= 240.0):
        fps = 25.0
    geometry = (width, height, fps)

    span = end - start
    workers = min(MAX_WORKERS, max(1, os.cpu_count() or 1))
    if span < 6.0 or workers == 1:
        samples = _track_range(source, start, end, samples_per_sec, analyze_width, geometry)
    else:
        workers = max(1, min(workers, int(span // 4)))
        chunk = span / workers
        ranges = [
            (start + index * chunk, end if index == workers - 1 else start + (index + 1) * chunk)
            for index in range(workers)
        ]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            parts = list(
                pool.map(
                    lambda r: _track_range(source, r[0], r[1], samples_per_sec, analyze_width, geometry),
                    ranges,
                )
            )
        samples = sorted((s for part in parts for s in part), key=lambda s: s[0])

    if not samples:
        return None

    known = [s for s in samples if s[1] == s[1]]  # drop NaN
    if len(known) < max(3, int(0.2 * len(samples))):
        return None

    # Fill gaps forward, then break the path into shots so a change of person
    # becomes a cut instead of a pan across the frame.
    filled: list[tuple[float, float]] = []
    carry = known[0][1]
    for abs_t, center, _ in samples:
        if center == center:
            carry = center
        filled.append((abs_t, carry))

    scale = min(1.0, analyze_width / float(width))
    shots = _cut_segments(filled, max(1, int(round(width * scale))))

    result: list[Segment] = []
    for shot_start, shot_end, points in shots:
        # Smooth each shot on its own so the crop glides inside a shot but never
        # eases across the jump into the next one.
        smoothed: list[tuple[float, float]] = []
        window: list[float] = []
        alpha = 0.5
        ema = points[0][1]
        for abs_t, value in points:
            window.append(value)
            if len(window) > 3:
                window.pop(0)
            target = sum(window) / len(window)
            ema = ema + (target - ema) * alpha
            smoothed.append((abs_t, ema))
        result.append((
            max(0.0, shot_start - start),
            max(0.0, shot_end - start),
            [(max(0.0, abs_t - start), value / scale) for abs_t, value in smoothed],
        ))
    return result
