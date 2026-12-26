"""Pure caption grouping, SRT export and clip candidate scoring.

These functions do not call a model or a subprocess. They take word timings
and audio facts and return ranked, non-overlapping 20 to 40 second windows.
"""

from __future__ import annotations

import re
from typing import Any

QUESTION_WORDS = {
    "what", "why", "how", "when", "where", "who", "which", "can", "could", "do",
    "does", "did", "is", "are", "should", "would", "will", "ever", "really",
}
PUNCH_WORDS = {
    "secret", "trick", "mistake", "wrong", "never", "stop", "truth", "nobody",
    "everyone", "actually", "instantly", "free", "fast", "biggest", "best",
    "worst", "problem", "reason", "rule", "hack", "tool", "proof", "number",
    "first", "two", "three", "million", "zero", "impossible", "simple",
}
HOOK_WORDS = {
    "here", "stop", "nobody", "most", "everyone", "how", "why", "what", "this",
    "the", "one", "three", "never", "if", "watch",
}
SENTENCE_END = re.compile(r"[.?!…]+[\"')\]]*$")
_QUESTION_START = re.compile(
    r"(?:^|[.?!]\s+)(what|why|how|when|where|who|which|can|could|do|does|did|is|are|should|would|will)\b",
    re.IGNORECASE,
)


def clean_word(text: str) -> str:
    return " ".join(str(text or "").split())


def normalise_words(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort word timings, drop empty or broken rows and clamp overlaps."""
    rows: list[dict[str, Any]] = []
    for item in words or []:
        text = clean_word(item.get("text", ""))
        if not text:
            continue
        try:
            start = max(0.0, float(item.get("start", 0.0)))
            end = max(start + 0.05, float(item.get("end", start + 0.2)))
        except (TypeError, ValueError):
            continue
        rows.append({"start": round(start, 3), "end": round(end, 3), "text": text})
    rows.sort(key=lambda row: (row["start"], row["end"]))
    return rows


def group_captions(
    words: list[dict[str, Any]],
    *,
    max_words: int = 3,
    max_chars: int = 22,
) -> list[dict[str, Any]]:
    """Group words into short caption cues for word-by-word highlighting."""
    rows = normalise_words(words)
    cues: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    length = 0
    for word in rows:
        text = word["text"]
        next_length = length + (1 if current else 0) + len(text)
        ends_sentence = bool(SENTENCE_END.search(text))
        if current and (len(current) >= max_words or next_length > max_chars):
            cues.append(_cue(current))
            current = []
            length = 0
        if not current:
            next_length = len(text)
        current.append(word)
        length = next_length
        if ends_sentence:
            cues.append(_cue(current))
            current = []
            length = 0
    if current:
        cues.append(_cue(current))
    # Keep cues from overlapping each other; the active word stays visible.
    for index in range(len(cues) - 1):
        if cues[index]["end"] > cues[index + 1]["start"]:
            cues[index]["end"] = cues[index + 1]["start"]
    return cues


def _cue(words: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "start": words[0]["start"],
        "end": words[-1]["end"],
        "words": [dict(word) for word in words],
        "text": " ".join(word["text"] for word in words),
    }


def _srt_time(seconds: float) -> str:
    total_ms = int(round(max(0.0, seconds) * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def build_srt(cues: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for index, cue in enumerate(cues, start=1):
        lines.append(str(index))
        lines.append(f"{_srt_time(cue['start'])} --> {_srt_time(cue['end'])}")
        lines.append(cue["text"])
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def slice_words(
    words: list[dict[str, Any]], start: float, end: float
) -> list[dict[str, Any]]:
    """Return words inside a window, shifted so the window starts at zero."""
    sliced: list[dict[str, Any]] = []
    for word in normalise_words(words):
        middle = (word["start"] + word["end"]) / 2
        if middle < start or middle >= end:
            continue
        sliced.append(
            {
                "start": round(max(0.0, word["start"] - start), 3),
                "end": round(max(0.05, min(end, word["end"]) - start), 3),
                "text": word["text"],
            }
        )
    return sliced


def _loudness_at(windows: list[dict[str, Any]] | None, start: float, end: float) -> float | None:
    if not windows:
        return None
    values: list[float] = []
    for window in windows:
        try:
            w_start = float(window.get("start", 0.0))
            w_end = float(window.get("end", 0.0))
            lufs = float(window.get("lufs"))
        except (TypeError, ValueError):
            continue
        if w_end <= w_start:
            continue
        overlap = max(0.0, min(end, w_end) - max(start, w_start))
        if overlap > 0:
            values.append(lufs)
    if not values:
        return None
    return sum(values) / len(values)


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _window_text(words: list[dict[str, Any]], start: float, end: float) -> str:
    return " ".join(
        word["text"] for word in words if start <= (word["start"] + word["end"]) / 2 < end
    )


def _title_from(text: str, limit: int = 8) -> str:
    words = [re.sub(r"^[^\w]+|[^\w!?]+$", "", item) for item in text.split()]
    words = [item for item in words if item]
    title = " ".join(words[:limit])
    return (title[:60].strip() or "Clip candidate")


def pick_clip_candidates(
    words: list[dict[str, Any]],
    duration: float,
    *,
    min_len: float = 20.0,
    max_len: float = 40.0,
    max_clips: int = 5,
    loudness_windows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Find strong 20 to 40 second moments from word timings.

    Score inputs: how much of the window is speech, loudness against the
    median, questions asked, punchline words, an exclamation and a clean
    sentence ending. Windows are cut on sentence boundaries where possible.
    The best non-overlapping windows are returned in time order.
    """
    rows = normalise_words(words)
    total = float(duration or 0.0)
    if not rows or total < min_len:
        return []

    # End of each sentence and start of each sentence give clean cut points.
    sentence_starts: list[float] = [rows[0]["start"]]
    sentence_ends: list[float] = []
    for index, word in enumerate(rows):
        if SENTENCE_END.search(word["text"]):
            sentence_ends.append(word["end"])
            if index + 1 < len(rows):
                sentence_starts.append(rows[index + 1]["start"])
    last_end = min(total, rows[-1]["end"])
    if not sentence_ends or sentence_ends[-1] < last_end - 0.5:
        sentence_ends.append(last_end)

    all_loudness = [
        float(item.get("lufs"))
        for item in (loudness_windows or [])
        if item.get("lufs") is not None
    ]
    median_lufs = _median(all_loudness)

    candidates: list[dict[str, Any]] = []
    seen: set[tuple[float, float]] = set()
    for start in sentence_starts:
        if start > total - min_len:
            continue
        ends = [end for end in sentence_ends if min_len <= end - start <= max_len]
        if not ends:
            # No sentence ends in range: cut at the last word before max_len.
            inside = [word["end"] for word in rows if start + min_len <= word["end"] <= start + max_len]
            if inside:
                ends = [inside[-1]]
        for end in ends:
            key = (round(start, 2), round(end, 2))
            if key in seen:
                continue
            seen.add(key)
            inside_words = [
                word
                for word in rows
                if start <= (word["start"] + word["end"]) / 2 < end
            ]
            if len(inside_words) < 6:
                continue
            length = end - start
            text = " ".join(word["text"] for word in inside_words)
            speech = sum(word["end"] - word["start"] for word in inside_words)
            speech_ratio = min(1.0, speech / max(0.1, length))
            score = 0.0
            reasons: list[str] = []

            # Dense speech is usually better than long silences.
            score += speech_ratio * 4.0
            if speech_ratio >= 0.62:
                reasons.append(f"dense speech ({round(speech_ratio * 100)}% voiced)")

            # Loudness compared with the median window.
            loud = _loudness_at(loudness_windows, start, end)
            if loud is not None and all_loudness:
                delta = loud - median_lufs
                score += max(-1.0, min(3.0, delta * 0.6))
                if delta >= 1.0:
                    reasons.append(f"louder than the recording average (+{delta:.1f} LU)")

            # Questions.
            questions = _QUESTION_START.findall(text)
            question_marks = text.count("?")
            question_count = max(len(questions), question_marks)
            if question_count:
                score += min(3.0, 1.6 * question_count)
                reasons.append(f"asks a question ({question_count})")

            # Punchline words.
            lowered = [re.sub(r"[^\w]", "", word["text"]).lower() for word in inside_words]
            punch = sorted({word for word in lowered if word in PUNCH_WORDS})
            if punch:
                score += min(2.4, 0.8 * len(punch))
                reasons.append("punch words: " + ", ".join(punch[:3]))

            # Exclamation and clean ending.
            if "!" in text:
                score += 0.5
            if SENTENCE_END.search(inside_words[-1]["text"]):
                score += 0.8
                reasons.append("ends on a full sentence")

            # Hook: first words should open strong.
            first_words = [re.sub(r"[^\w]", "", word["text"]).lower() for word in inside_words[:3]]
            if any(word in HOOK_WORDS for word in first_words):
                score += 0.7
                reasons.append("strong opening words")

            # Prefer 24 to 32 seconds, close to the sweet spot.
            distance = abs(length - 28.0)
            score += max(0.0, 1.2 - distance * 0.08)

            # Penalise windows that start mid-sentence (when known).
            starts_clean = any(abs(start - point) < 0.05 for point in sentence_starts)
            if not starts_clean:
                score -= 0.4

            candidates.append(
                {
                    "id": "",
                    "start": round(start, 2),
                    "end": round(end, 2),
                    "duration": round(length, 2),
                    "score": round(score, 2),
                    "reasons": reasons[:5],
                    "title": _title_from(text),
                    "text": text,
                }
            )

    # Pick highest scoring, then drop heavy overlaps.
    ranked = sorted(candidates, key=lambda item: (-item["score"], item["start"]))
    picked: list[dict[str, Any]] = []
    for candidate in ranked:
        overlap = False
        for chosen in picked:
            shared = min(candidate["end"], chosen["end"]) - max(candidate["start"], chosen["start"])
            if shared > 0.01:
                overlap = True
                break
        if not overlap:
            picked.append(candidate)
        if len(picked) >= max_clips:
            break
    picked.sort(key=lambda item: item["start"])
    for index, candidate in enumerate(picked, start=1):
        candidate["id"] = f"clip-{index}"
    return picked
