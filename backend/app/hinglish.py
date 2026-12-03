from __future__ import annotations

import re
from typing import Any

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_ROMAN = re.compile(r"[A-Za-z~\u0300-\u036F\u0100-\u024F\u1E00-\u1EFF]+")

# Characters sanscript leaves behind (candra vowels) or that we want as punctuation.
_PRE = str.maketrans(
    {
        "ऑ": "ओ",
        "ऍ": "ए",
        "ॲ": "अ",
        "ऱ": "र",
        "ऴ": "ल",
        "ऩ": "न",
        "ॐ": "ओम्",
        "।": ".",
        "॥": ".",
    }
)

# IAST letters with no plain-ASCII equivalent.
_LETTERS = {
    "ā": "aa",
    "ī": "i",
    "ū": "u",
    "ṝ": "ri",
    "ṛ": "ri",
    "ḷ": "li",
    "ḥ": "h",
    "ṭ": "t",
    "ḍ": "d",
    "ṇ": "n",
    "ś": "sh",
    "ṣ": "sh",
    "ñ": "n",
    "ṅ": "n",
}

_VOWELS = set("aeiouāīūṛ")


def _latinize(run: str) -> str:
    """Turn one IAST word into a readable Hinglish spelling."""
    # Tilde stands in for the candrabindu (हाँ -> haan).
    run = re.sub(r"[\u0300-\u036F]", "", run).replace("~", "n")
    # Anusvara takes the nasal of the following consonant: mumbai, zindagi, maine.
    run = re.sub(r"ṃ[nN]", "n", run)
    run = re.sub(r"ṃ(?=[pbm])", "m", run)
    run = run.replace("ṃ", "n")
    # च / छ: 'c' becomes 'ch', but छ is already 'ch' and needs 'chh'.
    run = run.replace("ch", "\x01").replace("c", "ch").replace("\x01", "chh")
    # Final long 'a' reads short (nikālā -> nikaala); the inherent short 'a' is
    # dropped entirely at the end of a word (episoḍa -> episod).
    if run.endswith("ā"):
        run = run[:-1] + "a"
    elif len(run) > 2 and run.endswith("a") and run[-2] not in _VOWELS:
        run = run[:-1]
    for old, new in _LETTERS.items():
        run = run.replace(old, new)
    return run


def _convert(text: str) -> str:
    from indic_transliteration import sanscript

    roman = sanscript.transliterate(text.translate(_PRE), sanscript.DEVANAGARI, sanscript.IAST)
    roman = re.sub(r"jñ", "gy", roman)  # ज्ञान reads as 'gyaan'
    roman = _ROMAN.sub(lambda match: _latinize(match.group(0)), roman)
    # Anything sanscript could not map must not reach the video as a missing glyph.
    return _DEVANAGARI.sub("", roman)


def to_hinglish(text: str) -> str:
    """Transliterate Devanagari into readable Hinglish; leave other text untouched."""
    if not text or not _DEVANAGARI.search(text):
        return text

    def convert_token(match: re.Match[str]) -> str:
        token = match.group(0)
        if not _DEVANAGARI.search(token):
            return token
        try:
            return _convert(token)
        except Exception:  # noqa: BLE001 - never fail a job over a caption
            return token

    try:
        return re.sub(r"\S+", convert_token, text)
    except Exception:  # noqa: BLE001
        return text


def has_devanagari(text: str) -> bool:
    return bool(text and _DEVANAGARI.search(text))


def romanize_transcript(transcript: dict[str, Any]) -> bool:
    """Rewrite words/segments in place, keeping the 1:1 word/timing mapping."""
    words = transcript.get("words") or []
    segments = transcript.get("segments") or []
    if not any(has_devanagari(str(w.get("word", ""))) for w in words) and not any(
        has_devanagari(str(s.get("text", ""))) for s in segments
    ):
        return False

    for word in words:
        word["word"] = to_hinglish(str(word.get("word", "")))
    for segment in segments:
        segment["text"] = to_hinglish(str(segment.get("text", "")))
    return True
