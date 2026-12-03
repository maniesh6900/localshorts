from __future__ import annotations

import json
import math
import re
from typing import Any, Callable

import httpx

ProgressFn = Callable[[str, float], None]
SYSTEM_PROMPT = (
    "You are a senior short-form video editor who has cut thousands of viral TikTok, "
    "Reels and YouTube Shorts. You pick moments that open with a strong hook, stand on "
    "their own without setup, and end on a satisfying point. You always answer with JSON."

    "IMPORTANT: Detect crowd laughter moments. If the crowd is laughing, add approximately 10 seconds BEFORE the laugh starts and end the clip AFTER the laughter stops. "
    "Look for patterns like: [laughter], [applause], crowd laughing, audience laughing in the transcript. "
    "When you detect laughter, adjust clip start to ~10s before the laughter moment and clip end to ~2-3s after laughter ends."
)


def _base(settings: dict[str, Any]) -> str:
    return str(settings.get("ollama_url") or "http://localhost:11434").rstrip("/")


def list_models(settings: dict[str, Any]) -> list[str]:
    try:
        response = httpx.get(f"{_base(settings)}/api/tags", timeout=5)
        response.raise_for_status()
        return [m["name"] for m in response.json().get("models", [])]
    except (httpx.HTTPError, ValueError):
        return []


def resolve_model(settings: dict[str, Any]) -> str:
    model = (settings.get("ollama_model") or "").strip()
    if model:
        return model
    models = list_models(settings)
    if not models:
        raise RuntimeError(
            "Ollama is not reachable. Start Ollama and pull a model, e.g. `ollama pull qwen2.5:7b`."
        )
    return models[0]


def ping(settings: dict[str, Any]) -> dict[str, Any]:
    try:
        response = httpx.get(f"{_base(settings)}/api/tags", timeout=5)
        response.raise_for_status()
        models = [m["name"] for m in response.json().get("models", [])]
        return {"ok": True, "models": models, "error": ""}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "models": [], "error": str(exc)}


# Model name -> whether it accepts the `think` flag. Reasoning models (gpt-oss,
# qwen3) spend the whole output budget on hidden reasoning at the default effort
# and answer with an empty message, which used to silently drop a whole window.
_thinking_support: dict[str, bool] = {}


def _chat(settings: dict[str, Any], messages: list[dict[str, str]]) -> str:
    model = resolve_model(settings)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.4, "num_ctx": 16384, "num_predict": 4096},
    }
    if _thinking_support.get(model) is not False:
        payload["think"] = "low"
    try:
        response = httpx.post(f"{_base(settings)}/api/chat", json=payload, timeout=600)
        if response.status_code == 400 and "does not support thinking" in response.text:
            _thinking_support[model] = False
            payload.pop("think", None)
            response = httpx.post(f"{_base(settings)}/api/chat", json=payload, timeout=600)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Ollama request failed: {exc}") from exc
    if "think" in payload:
        _thinking_support[model] = True
    body = response.json()
    content = str(body.get("message", {}).get("content") or "")
    if not content.strip() and body.get("done_reason") == "length":
        raise RuntimeError(
            f"{model} used its whole output budget on reasoning and returned nothing."
        )
    return content


def _parse_json(text: str) -> dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    raise ValueError("The model did not return valid JSON.")


def _transcript_block(segments: list[dict[str, Any]], start: float, end: float) -> str:
    lines = []
    for segment in segments:
        if segment["end"] <= start or segment["start"] >= end:
            continue
        lines.append(f"[{segment['start']:.1f}-{segment['end']:.1f}] {segment['text']}")
    return "\n".join(lines)


def _validate(
    raw: list[Any],
    window_start: float,
    window_end: float,
    duration: float,
    min_len: float,
    max_len: float,
) -> list[dict[str, Any]]:
    clips: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            continue
        start = max(window_start, min(start, duration))
        end = max(window_start, min(end, duration, window_end))
        if end - start < min_len * 0.6 or end - start > max_len * 1.35:
            continue
        score = item.get("score")
        try:
            score = max(0, min(100, int(float(score))))
        except (TypeError, ValueError):
            score = 70
        clips.append({
            "start": round(start, 2),
            "end": round(end, 2),
            "score": score,
            "title": str(item.get("title") or "Untitled moment").strip()[:90],
            "hook": str(item.get("hook") or "").strip()[:70],
            "reason": str(item.get("reason") or "").strip()[:240],
            "caption": str(item.get("caption") or "").strip()[:600],
            "source": "ai",
        })
    return clips


def _add_clips(existing: list[dict[str, Any]], found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge freshly found clips into the set without ever discarding a clip that
    is already there. Previously the clips were re-sorted by score and a new
    clip could displace two already-kept ones, which quietly shrank the total
    below the number the user asked for. We only append clips that do not
    overlap an already-kept one, so the requested count can only grow. The final
    cut to the user's count happens later, keeping the highest scores."""
    kept = list(existing)
    for clip in sorted(found, key=lambda c: c.get("score", 0), reverse=True):
        if any(clip["start"] < k["end"] - 1.0 and clip["end"] > k["start"] + 1.0 for k in kept):
            continue
        kept.append(clip)
    return sorted(kept, key=lambda c: c["start"])


def _window_count(duration: float, count: int = 1, min_len: int = 0) -> int:
    """How many slices of the timeline to analyse separately.

    Long videos are always split so a single prompt never sees a whole hour.
    Short requests are split too: one window for a multi-clip request makes the
    model pick every clip from the opening minutes, so 3+ clips are spread over
    at least 2-3 windows even on a short video.
    """
    if duration <= 20 * 60:
        base = 1
    else:
        base = min(4, int(duration // (18 * 60)) + 1)
    if count >= 3:
        # A window must still fit ~2 clips so it has something to choose from.
        max_fit = max(1, int(duration // max(1, min_len * 2)))
        base = max(base, min(4, math.ceil(count / 2), max_fit))
    return base


REVIEW_SYSTEM_PROMPT = (
    "You are a meticulous short-form video editor doing quality-control passes on clips "
    "that were already cut. Each pass you re-read the transcript around every cut, tighten "
    "the in/out points and sharpen the hook, title and caption. You never move a clip to a "
    "different moment and you never invent content. You always answer with JSON."
)


def _review_block(clips: list[dict[str, Any]], segments: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for index, clip in enumerate(clips):
        start, end = clip["start"], clip["end"]
        context = _transcript_block(segments, max(0.0, start - 8), end + 8)
        parts.append(
            f"### Clip {index}\n"
            f"Current cut: {start:.1f} → {end:.1f}s ({end - start:.1f}s)\n"
            f"Hook: {clip.get('hook') or '(none)'}\n"
            f"Title: {clip.get('title') or '(none)'}\n"
            f"Caption: {clip.get('caption') or '(none)'}\n"
            f"Score: {clip.get('score')}\n"
            f"Transcript around the cut (lines outside the cut are context):\n{context}"
        )
    return "\n\n".join(parts)


def _review_prompt(
    clips: list[dict[str, Any]],
    segments: list[dict[str, Any]],
    min_len: int,
    max_len: int,
    notes: str,
) -> str:
    previous = f"\nWhat you noted in the previous pass:\n{notes}\n" if notes else ""
    return f"""Review these {len(clips)} cuts and improve each one. This is a refinement pass, not a new selection.

Rules:
- Keep each clip on the same moment: the new cut must overlap the current one.
- You may move a start/end by up to ~15 seconds to trim filler, false starts, "um", repeated sentences, or to include the line that sets up the hook.
- Start on the hook and end on a complete thought. Each clip must stay between {min_len} and {max_len} seconds.
- Clips must not overlap each other.
- Rewrite the hook (max 8 words), title (max 8 words) and caption (with 3 hashtags) to be sharper, in the same language as the transcript. Never use Devanagari if the transcript is Hinglish.
- Only raise the score when the cut genuinely got better; lower it if it got worse. Spread the scores honestly.
- Return every clip, with its index unchanged.
{previous}
Reply with JSON exactly in this shape:
{{"clips": [{{"index": 0, "start": 12.4, "end": 45.9, "score": 88, "title": "Short title", "hook": "Opening line", "caption": "Caption #tag #tag #tag"}}], "notes": "One line on what you changed"}}

{_review_block(clips, segments)}"""


def _apply_review(
    clips: list[dict[str, Any]],
    raw: list[Any],
    duration: float,
    min_len: float,
    max_len: float,
) -> tuple[list[dict[str, Any]], int, float, float]:
    """Merge one review response back into the cuts, rejecting unsafe edits."""
    items = [item for item in raw if isinstance(item, dict)]
    by_index: dict[int, dict[str, Any]] = {}
    if any("index" in item for item in items):
        for item in items:
            try:
                by_index[int(item["index"])] = item
            except (TypeError, ValueError, KeyError):
                continue
    else:
        by_index = dict(enumerate(items))

    before = sum(float(c.get("score") or 0) for c in clips) / max(1, len(clips))
    out: list[dict[str, Any]] = []
    changed = 0

    for index, clip in enumerate(clips):
        item = by_index.get(index)
        new = dict(clip)
        accepted_cut = False
        if item:
            try:
                start = float(item.get("start", clip["start"]))
                end = float(item.get("end", clip["end"]))
            except (TypeError, ValueError):
                start, end = clip["start"], clip["end"]
            start = max(0.0, min(start, duration))
            end = max(0.0, min(end, duration))
            length_ok = min_len * 0.75 <= end - start <= max_len * 1.35
            near_ok = start >= clip["start"] - 15.0 and end <= clip["end"] + 15.0
            overlap = min(end, clip["end"]) - max(start, clip["start"])
            keeps_moment = end > start and overlap >= 0.5 * (end - start)
            if length_ok and near_ok and keeps_moment:
                new["start"] = round(start, 2)
                new["end"] = round(end, 2)
                accepted_cut = True
            for field, limit in (("title", 90), ("hook", 70), ("caption", 600)):
                value = str(item.get(field) or "").strip()
                if value:
                    new[field] = value[:limit]
            # A score only describes a cut that was actually used.
            if accepted_cut or (start, end) == (clip["start"], clip["end"]):
                try:
                    new["score"] = max(0, min(100, int(float(item.get("score", clip.get("score") or 70)))))
                except (TypeError, ValueError):
                    pass

        # Refined cuts must still not overlap the clips accepted before this one.
        if any(new["start"] < other["end"] - 1.0 and new["end"] > other["start"] + 1.0 for other in out):
            new["start"], new["end"] = clip["start"], clip["end"]
            if new.get("score") != clip.get("score"):
                new["score"] = clip.get("score")

        if any(new.get(key) != clip.get(key) for key in ("start", "end", "hook", "title", "caption", "score")):
            changed += 1
        out.append(new)

    after = sum(float(c.get("score") or 0) for c in out) / max(1, len(out))
    return out, changed, before, after


def refine(
    transcript: dict[str, Any],
    clips: list[dict[str, Any]],
    options: dict[str, Any],
    settings: dict[str, Any],
    on_progress: ProgressFn,
    passes: int | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Run the model over its own cuts a few times, improving them each pass."""
    duration = float(transcript.get("duration") or 0)
    segments = transcript.get("segments", [])
    min_len = int(options.get("min_length") or 20)
    max_len = int(options.get("max_length") or 60)
    if passes is None:
        passes = int(options.get("ai_passes") or 3)
    passes = max(1, min(4, passes))

    current = [dict(clip) for clip in clips]
    logs: list[str] = []
    notes = ""

    for index in range(passes):
        on_progress(f"AI review pass {index + 1} of {passes}…", (index / passes) * 100)
        block = _review_block(current, segments)
        if not block.strip():
            break
        try:
            content = _chat(
                settings,
                [
                    {"role": "system", "content": REVIEW_SYSTEM_PROMPT},
                    {"role": "user", "content": _review_prompt(current, segments, min_len, max_len, notes)},
                ],
            )
            parsed = _parse_json(content)
            raw = parsed.get("clips") or parsed.get("moments") or []
        except (RuntimeError, ValueError) as exc:
            logs.append(f"AI review pass {index + 1} skipped: {str(exc)[:140]}")
            continue

        updated, changed, before, after = _apply_review(current, raw, duration, min_len, max_len)
        current = updated
        notes = str(parsed.get("notes") or "").strip()[:400]
        logs.append(
            f"AI review pass {index + 1} of {passes}: improved {changed} of {len(current)} cuts "
            f"(average score {before:.0f} → {after:.0f})."
        )
        if changed == 0 and index >= 1:
            break

    on_progress("AI review done", 100)
    return current, logs


def _prompt(
    block: str,
    count: int,
    min_len: int,
    max_len: int,
    total: float,
    taken: list[dict[str, Any]] | None = None,
) -> str:
    used = ""
    if taken:
        ranges = ", ".join(f"{c['start']:.0f}-{c['end']:.0f}s" for c in taken[:12])
        used = f"- These moments are already selected, never return them again: {ranges}\n"
    return f"""Find the {count} best moments for vertical short-form clips in this transcript.

Transcript lines are formatted [start_seconds-end_seconds] text. The source video is {total:.0f} seconds long.

Rules:
- Each clip must be between {min_len} and {max_len} seconds long.
- Start on a hook (a question, bold claim, story beat) and end on a complete thought.
- Clips must not overlap and must use timestamps from this transcript.
- Spread the clips across the entire video: take them from the beginning, the middle and the end. Never cluster them all in the first minutes.
- The spoken words inside the clip must make sense with no extra context.
- AI must detect crowd laughter: add ~10 seconds before laughter starts and end 2-3 seconds after laughter stops. Look for [laughter], [applause], crowd laughing, audience laughing patterns. Adjust clip boundaries accordingly.
{used}- Return exactly {count} clips — never fewer.
- Write "hook" as one punchy opening line (max 8 words) that teases the clip, in the same language as the transcript. If the transcript is Hindi in Latin letters (Hinglish), write the hook and title in Hinglish too — never in Devanagari.
- Write "caption" as a short social caption with 3 hashtags.
- "score" is virality from 0-100; be honest and spread the scores.

Reply with JSON exactly in this shape:
{{"clips": [{{"start": 12.4, "end": 45.9, "score": 88, "title": "Short title", "hook": "Opening line", "reason": "Why it works", "caption": "Caption #tag #tag #tag"}}]}}

Transcript:
{block}"""


def _spread_picks(
    candidates: list[tuple[int, float, float, list[dict[str, Any]]]], needed: int
) -> list[tuple[int, float, float, list[dict[str, Any]]]]:
    """Pick candidates evenly along the timeline instead of by size.

    Sorting by amount of speech would cluster the filled clips in the busiest
    stretch and leave the end of the video unused, which is exactly the bug the
    user reported for small clip counts.
    """
    ordered = sorted(candidates, key=lambda item: item[1])
    if needed >= len(ordered):
        return ordered
    step = len(ordered) / needed
    chosen: list[tuple[int, float, float, list[dict[str, Any]]]] = []
    used: set[int] = set()
    for index in range(needed):
        target = min(len(ordered) - 1, int(index * step + step / 2))
        while target in used and target + 1 < len(ordered):
            target += 1
        while target in used and target > 0:
            target -= 1
        used.add(target)
        chosen.append(ordered[target])
    return sorted(chosen, key=lambda item: item[1])


def _select_spread(
    clips: list[dict[str, Any]], count: int, duration: float
) -> list[dict[str, Any]]:
    """Keep `count` clips with one from each stretch of the video.

    Picking the global top `count` by score let the model's favourite opening
    moments crowd out the middle and end of the video. Instead the timeline is
    split into `count` buckets and the best clip from each bucket is kept, so a
    3-clip request always spans start, middle and end when such clips exist.
    """
    if len(clips) <= count:
        return list(clips)
    if count <= 0:
        return []
    if duration <= 0:
        return sorted(clips, key=lambda c: c["score"], reverse=True)[:count]

    buckets: list[list[dict[str, Any]]] = [[] for _ in range(count)]
    for clip in clips:
        middle = (clip["start"] + clip["end"]) / 2
        index = min(count - 1, max(0, int(middle / duration * count)))
        buckets[index].append(clip)

    picked: list[dict[str, Any]] = []
    leftovers: list[dict[str, Any]] = []
    for bucket in buckets:
        bucket.sort(key=lambda c: c["score"], reverse=True)
        if bucket:
            picked.append(bucket[0])
            leftovers.extend(bucket[1:])
    if len(picked) < count:
        leftovers.sort(key=lambda c: c["score"], reverse=True)
        picked.extend(leftovers[: count - len(picked)])
    return picked


def _top_up_clips(
    existing: list[dict[str, Any]],
    needed: int,
    min_len: int,
    max_len: int,
    transcript: dict[str, Any],
) -> list[dict[str, Any]]:
    """Fill clips the AI did not return, using speech that is still uncovered.

    The free time between already-kept clips is packed into as many clips as
    fit, so a 10-clip request still produces 10 clips when the video is long
    enough. Only gaps that contain speech are used, and the picks are spread
    along the timeline so the whole video gets covered.
    """
    duration = float(transcript.get("duration") or 0)
    segments = [s for s in transcript.get("segments", []) if s.get("text")]
    if not needed or not segments or duration <= 0:
        return []
    # Choose a length that lets all requested clips fit when the video is short.
    length = max(min_len, min(max_len, duration / max(1, needed + len(existing))))

    # Free intervals not covered by a kept clip (1s of breathing room).
    taken = sorted((float(c["start"]), float(c["end"])) for c in existing)
    free: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in taken:
        if start - 1.0 > cursor:
            free.append((cursor, start - 1.0))
        cursor = max(cursor, end + 1.0)
    if duration - cursor >= min_len:
        free.append((cursor, duration))

    # Pack each free gap into non-overlapping candidates, skipping silent ones.
    candidates: list[tuple[int, float, float, list[dict[str, Any]]]] = []
    for gap_start, gap_end in free:
        pos = gap_start
        while gap_end - pos >= min_len:
            clip_end = min(gap_end, pos + length)
            inside = [s for s in segments if s["end"] > pos and s["start"] < clip_end]
            words = sum(len(str(s.get("text", "")).split()) for s in inside)
            if words:
                candidates.append((words, pos, clip_end, inside))
            pos = clip_end

    clips: list[dict[str, Any]] = []
    for _, start, end, inside in _spread_picks(candidates, needed):
        if len(clips) >= needed:
            break
        text = " ".join(str(s.get("text", "")) for s in inside)[:200]
        clips.append(
            {
                "start": round(start, 2),
                "end": round(end, 2),
                "score": 0,
                "title": (inside[0]["text"][:60] if inside else f"Moment {len(existing) + len(clips) + 1}"),
                "hook": "",
                "reason": "Filled in automatically — the AI returned fewer clips than requested.",
                "caption": text,
                "source": "heuristic",
            }
        )
    return clips


def analyze(
    transcript: dict[str, Any],
    options: dict[str, Any],
    settings: dict[str, Any],
    on_progress: ProgressFn,
) -> tuple[list[dict[str, Any]], str]:
    duration = float(transcript.get("duration") or 0)
    segments = transcript.get("segments", [])
    count = int(options.get("clip_count") or 5)
    min_len = int(options.get("min_length") or 20)
    max_len = int(options.get("max_length") or 60)

    windows = _window_count(duration, count, min_len)
    window_size = duration / windows
    per_window = max(1, math.ceil(count / windows))
    all_clips: list[dict[str, Any]] = []
    errors: list[str] = []

    # Ask every window for a share of the clips. We run up to 3 rounds.
    # In round 0 every window asks for `per_window` moments.
    # In later rounds each window asks only for enough to cover the global deficit.
    for sweep in range(3):
        if len(all_clips) >= count:
            break
        before_sweep = len(all_clips)
        for index in range(windows):
            # The first sweep visits every window even after the count is met so
            # the picks cover the whole video; later sweeps only fill a deficit.
            if sweep > 0 and len(all_clips) >= count:
                break
            deficit = count - len(all_clips)
            start = index * window_size
            end = min(duration, start + window_size)
            block = _transcript_block(segments, start, end)
            if not block.strip():
                continue
            # ask for enough to cover the remaining deficit across remaining windows
            if sweep == 0:
                want = per_window
            else:
                remaining_windows = windows - index
                want = max(1, math.ceil(max(1, deficit) / remaining_windows))
            label = "Asking the AI for the best moments" if sweep == 0 else "Filling in the missing clips"
            on_progress(f"{label} ({index + 1}/{windows})…", 55 + index * 2 + sweep)
            found: list[dict[str, Any]] = []
            try:
                content = _chat(
                    settings,
                    [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": _prompt(block, want, min_len, max_len, duration, all_clips)},
                    ],
                )
                parsed = _parse_json(content)
                raw = parsed.get("clips") or parsed.get("moments") or []
                found = _validate(raw, start, end, duration, min_len, max_len)
                all_clips = _add_clips(all_clips, found)
            except (RuntimeError, ValueError) as exc:
                errors.append(str(exc))
        # If a whole sweep produced no new clips, stop early.
        if len(all_clips) == before_sweep:
            break

    # Keep `count` cuts spread over the whole video when the AI offered more.
    clips = sorted(_select_spread(all_clips, count, duration), key=lambda c: c["start"])

    # If we still have fewer than requested, fill the gap with heuristic clips.
    filled: list[dict[str, Any]] = []
    if len(clips) < count:
        filled = _top_up_clips(clips, count - len(clips), min_len, max_len, transcript)
        clips = sorted(clips + filled, key=lambda c: c["start"])

    warning = ""
    if not clips:
        clips = heuristic_clips(transcript, count, min_len, max_len)
        warning = (
            "The AI could not produce usable clips, so evenly spaced moments were used. "
            f"Details: {'; '.join(errors)[:300]}"
        )
    elif len(clips) < count:
        reasons: list[str] = []
        if errors:
            reasons.append(f"some AI requests failed ({'; '.join(errors)[:200]})")
        if duration < count * min_len:
            reasons.append(
                f"a {duration:.0f}s video cannot fit {count} clips of at least {min_len}s each"
            )
        if not reasons:
            # The AI returned some clips but not enough – that's why we filled.
            reasons.append(
                "the AI returned fewer usable moments than requested"
            )
        warning = f"Only {len(clips)} of {count} clips could be made: {'; '.join(reasons)}."
    elif filled:
        warning = (
            f"Filled {len(filled)} of {count} clips from evenly spaced moments "
            "because the AI returned fewer than requested."
        )

    return clips, warning


def heuristic_clips(
    transcript: dict[str, Any], count: int, min_len: int, max_len: int
) -> list[dict[str, Any]]:
    """Evenly spaced fallback so a job still produces reviewable clips."""
    segments = [s for s in transcript.get("segments", []) if s.get("text")]
    duration = float(transcript.get("duration") or 0)
    if not segments or duration <= 0:
        return []
    target = max(min_len, min(max_len, 35))
    clips: list[dict[str, Any]] = []
    step = duration / max(1, count)
    for index in range(count):
        start = index * step
        end = min(duration, start + target)
        inside = [s for s in segments if s["start"] >= start and s["start"] < end]
        first = inside[0]["text"] if inside else ""
        text = " ".join(s["text"] for s in inside)[:200]
        clips.append({
            "start": round(start, 2),
            "end": round(end, 2),
            "score": 0,
            "title": (first[:60] or f"Moment {index + 1}"),
            "hook": "",
            "reason": "Evenly spaced fallback — the AI step did not return clips.",
            "caption": text,
            "source": "heuristic",
        })
    return clips
