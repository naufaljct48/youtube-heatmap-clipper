"""Extract a readable line and nearby context without inventing transcript text."""

import re

from transcript import trim

# Conversational fillers make poor standalone headlines, especially in podcast clips.
FILLERS = frozenset(
    re.findall(
        r"\w+",
        """aku saya kamu dia kita itu ini yang ke di dari dan sama tuh sih nah ya iya
    kan deh gitu terus jadi juga eh oh lah bang heeh kayak udah ada untuk kalau
    banget emang pas si nih guys oke dengan tapi karena dalam aja lagi
    and but the for from so yeah okay this that just then well you my i is it
    was we there here like to a an in of on""",
    )
)
LEADING = re.compile(
    r"^(?:(?:nah|terus|jadi|eh|oh|ya|oke|well|yeah|okay|so)\b[ ,]+)+", re.IGNORECASE
)
TRAILING = re.compile(
    r"(?:[ ,]+(?:bang|tuh|sih|gitu|kan|nih|ya|deh|guys))+$", re.IGNORECASE
)


def describe(track, start, end):
    clipped = trim(track, start, end)
    if not clipped or not clipped.cues:
        return {}
    # YouTube lines are display windows. Join them before looking for sentence breaks.
    sentences = []
    pending = ""
    previous = 0
    since = 0
    for cue in clipped.cues:
        if pending and cue.start - previous >= 1.2:
            sentences.append((since, pending))
            pending = ""
        line = re.sub(r"\[[^\]]{1,36}\]", "", cue.text).strip()
        if not line:
            continue
        for part in re.split(r'(?<=[.!?。！？])\s+|(?<=[.!?。！？]["”])\s+', line):
            if not pending:
                since = cue.start
            pending = (pending + " " + part).strip()
            if re.search(r'[.!?。！？]["”]?$', part) or len(pending) > 200:
                sentences.append((since, pending))
                pending = ""
        previous = cue.end
    if pending:
        sentences.append((since, pending))
    options = []
    length = end - start
    for i, (at, sentence) in enumerate(sentences):
        # Prefer a complete sentence. Use a clause only if the sentence is too long.
        parts = re.split(r"[,;:]\s+", sentence) if len(sentence) > 74 else [sentence]
        if max(map(len, parts)) > 80:
            # Some automatic tracks have no punctuation at all.
            parts = [sentence[:70].rsplit(" ", 1)[0] + "…"]
        for part in parts:
            text = TRAILING.sub("", LEADING.sub("", part.strip(' "“”.,;:!'))).strip()
            words = re.findall(r"\w+(?:-\w+)*", text.lower())
            useful = set(words) - FILLERS
            if len(text) < 12 or len(text) > 80 or not useful:
                continue
            score = (
                1.5 * min(5, len(useful))
                - abs(len(words) - 7) * 0.45
                - abs(at - length / 2) / length * 4
                + (3 if len(parts) == 1 else 0)
                - (2 if "tuh" in words or "sih" in words else 0)
                - (2.5 if set(words) & {"terus", "eh", "gitu", "bang"} else 0)
                - (7 if text.endswith("…") else 0)
                - (2 if len(parts) > 1 and part == parts[0] else 0)
                + (0.8 if text.endswith("?") else 0)
                + (0.7 if any(w.isdigit() for w in words) else 0)
                - (
                    3
                    if i == len(sentences) - 1
                    and not sentence.endswith((".", "?", "!"))
                    else 0
                )
                - (
                    2
                    if words[-1]
                    in {"dan", "atau", "yang", "di", "ke", "the", "and", "to"}
                    else 0
                )
            )
            options.append((score, i, text))
    if not options:
        return {}
    _, idx, title = max(options)
    # The description is a separate, verbatim line near the selected sentence.
    context = ""
    for neighbor in (idx + 1, idx - 1, idx + 2, idx - 2):
        if 0 <= neighbor < len(sentences):
            other = sentences[neighbor][1]
            if (
                len(other) >= 22
                and title.casefold() not in other.casefold()
                and re.search(r'[.!?。！？]["”]?$', other)
            ):
                context = (
                    other if len(other) <= 118 else other[:115].rsplit(" ", 1)[0] + "…"
                )
                break
    return {"title": title[:1].upper() + title[1:], "excerpt": context}
