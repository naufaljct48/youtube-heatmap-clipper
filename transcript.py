"""Select an original caption track, trim to a clip and keep measured word times."""

import json
import re
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from sources import number, youtube


@dataclass(frozen=True)
class Token:
    start: float
    end: float
    word: str


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str
    words: tuple[Token, ...] = ()


@dataclass(frozen=True)
class Track:
    name: str
    cues: tuple[Cue, ...]


def clean(text):
    return " ".join(text.split())


def parse_srt(text):
    if not isinstance(text, str) or len(text) > 2_000_000:
        raise ValueError("Invalid SRT (max 2 MB)")

    def seconds(value):
        h, m, s, ms = map(int, re.split(r"[:,.]", value))
        return 3600 * h + 60 * m + s + ms / 1000

    stamp = r"(\d{1,3}:[0-5]\d:[0-5]\d[,.]\d{3})"
    cues = []
    blocks = re.split(r"\n[ \t]*\n+", text.replace("\r", "").lstrip("\ufeff").strip())
    for i, block in enumerate(blocks, 1):
        match = re.fullmatch(
            rf"(?:\d+\s+)?{stamp}\s*-->\s*{stamp}\s*\n(.+)", block, re.DOTALL
        )
        if not match or "-->" in match[3]:
            raise ValueError(f"Invalid SRT cue {i}")
        a, b = seconds(match[1]), seconds(match[2])
        line = clean(
            re.sub(r"</?(?:i|b|u|font)(?: [^>]*)?>", "", match[3], flags=re.IGNORECASE)
        )
        if not line or b <= a or (cues and a < cues[-1].end) or len(line) > 800:
            raise ValueError(f"Invalid or overlapping SRT cue {i}")
        cues.append(Cue(a, b, line))
    return Track("SRT", tuple(cues))


def parse_json3(raw, automatic):
    rows = []
    for event in raw.get("events", []):
        parts = event.get("segs") or []
        if not parts or "tStartMs" not in event:
            continue
        start = number(event["tStartMs"]) / 1000
        end = start + number(event.get("dDurationMs", 0)) / 1000
        timed = [
            (start + number(p.get("tOffsetMs", 0)) / 1000, p.get("utf8", ""))
            for p in parts
            if p.get("utf8", "").strip()
        ]
        if timed and end > start >= 0:
            rows.append((start, end, timed))
    cues = []
    for i, (a, b, parts) in enumerate(rows):
        # Rolling YouTube windows outlive the spoken line.
        if i + 1 < len(rows):
            b = min(b, rows[i + 1][0])
        if b <= a:
            continue
        if automatic and (len(parts) == 1 or any(t > a for t, _ in parts)):
            tokens = []
            for j, (t, text) in enumerate(parts):
                stop = parts[j + 1][0] if j + 1 < len(parts) else b
                stop = min(stop, b, t + 0.8)
                if t < stop:
                    tokens.append(Token(t, stop, clean(text)))
            if tokens:
                cues.append(
                    Cue(
                        tokens[0].start,
                        tokens[-1].end,
                        " ".join(w.word for w in tokens),
                        tuple(tokens),
                    )
                )
        else:
            line = clean("".join(s for _, s in parts))
            if line:
                cues.append(Cue(a, b, line))
    return tuple(cues)


@lru_cache(maxsize=8)
def download_track(key, code, automatic, window):
    if not re.fullmatch(r"[a-zA-Z0-9-]{2,32}", code):
        raise ValueError("Invalid subtitle language")
    with TemporaryDirectory() as tmp:
        youtube(
            key,
            "--skip-download",
            "--write-auto-subs" if automatic else "--write-subs",
            "--sub-langs",
            code,
            "--sub-format",
            "json3",
            "-o",
            str(Path(tmp) / "track.%(ext)s"),
            timeout=50,
        )
        file = Path(tmp) / f"track.{code}.json3"
        if not file.is_file() or file.stat().st_size > 16_000_000:
            raise ValueError("No usable YouTube track")
        cues = parse_json3(json.loads(file.read_bytes()), automatic)
        if not cues:
            raise ValueError("Empty YouTube track")
        return Track(("YouTube ASR" if automatic else "YouTube") + " · " + code, cues)


def source_track(info, settings, stage=lambda name: None, *, required=False):
    if not settings.subtitle:
        return None
    if settings.subtitle_source == "srt":
        return parse_srt(settings.subtitle_srt)
    if settings.subtitle_source == "whisper":
        return None
    stage("subtitle_source")
    language = settings.language
    original = info.get("original_captions", [])
    if language == "auto":
        candidates = original or info.get("manual_captions", [])
        if candidates:
            language = candidates[0].split("-")[0]
    for automatic, codes in [
        (False, info.get("manual_captions", [])),
        (True, original),
    ]:
        for code in codes:
            if code.removesuffix("-orig").split("-")[0] != language:
                continue
            try:
                return download_track(
                    info["id"], code, automatic, int(time.monotonic() // 900)
                )
            except (RuntimeError, ValueError, OSError, TypeError, AttributeError):
                continue
    if required or settings.subtitle_source == "youtube":
        raise ValueError("No matching YouTube captions. Choose Whisper or import SRT.")
    return None


def trim(track, start, end):
    if not track:
        return None
    result = []
    for cue in track.cues:
        if cue.start >= end or cue.end <= start:
            continue
        if cue.words:
            # Suppress a flash from the first word of the next sentence at a cut.
            if cue.end > end and end - cue.start < 0.25:
                continue
            words = tuple(
                Token(max(0, w.start - start), min(end, w.end) - start, w.word)
                for w in cue.words
                if start - 0.08 <= w.start < end - 0.04 and w.end > start
            )
            if words:
                result.append(
                    Cue(
                        words[0].start,
                        words[-1].end,
                        " ".join(w.word for w in words),
                        words,
                    )
                )
        else:
            result.append(
                Cue(max(0, cue.start - start), min(cue.end, end) - start, cue.text)
            )
    return Track(track.name, tuple(result))


def review_rows(track):
    return [
        {"start": round(c.start, 3), "end": round(c.end, 3), "text": c.text}
        for c in track.cues
    ]


def apply_edits(track, edits):
    if not edits:
        return track
    if not track or not isinstance(edits, list) or len(edits) != len(track.cues):
        raise ValueError("Transcript changed. Review captions again.")
    changes = []
    for row, cue in zip(edits, track.cues, strict=True):
        if (
            not isinstance(row, dict)
            or row.get("original") != cue.text
            or row.get("start") != round(cue.start, 3)
            or not isinstance(row.get("text"), str)
            or len(row["text"]) > 800
        ):
            raise ValueError(
                "Invalid edit or changed transcript. Review captions again."
            )
        text = clean(row["text"])
        if not text:
            continue
        if text == cue.text:
            changes.append(cue)
            continue
        # Only reuse measured boundaries for one-to-one corrections.
        parts = text.split()
        words = (
            tuple(
                replace(w, word=piece)
                for w, piece in zip(cue.words, parts, strict=True)
            )
            if len(parts) == len(cue.words)
            else ()
        )
        changes.append(replace(cue, text=text, words=words))
    if not changes:
        raise ValueError("All captions were removed")
    return Track(track.name + " · edited", tuple(changes))
