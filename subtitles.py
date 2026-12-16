"""Short, timed phrases for plain SRT and resolution-aware libass burn-in."""

import re
import shutil
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from media_tools import ROOT

FONTS = {
    "Montserrat": "Montserrat",
    "Plus Jakarta Sans": "Plus_Jakarta_Sans",
    "Roboto": "Roboto",
}
STYLES = ("highlight", "clean", "box")
SIZES = {"small": 0.077, "medium": 0.094, "large": 0.112}


@dataclass(frozen=True)
class Word:
    start: int  # ASS uses centiseconds
    end: int
    text: str
    timed: bool = True


def words(segments, limit):
    result = []
    for seg in segments:
        for token in getattr(seg, "words", None) or [seg]:
            text = " ".join(getattr(token, "word", seg.text).split())
            if not text:
                continue
            start = min(limit - 1, max(0, round(token.start * 100)))
            end = min(limit, max(start + 1, round(token.end * 100)))
            if result and start <= result[-1].start:
                previous = result.pop()
                start, end = previous.start, max(previous.end, end)
                text = join([previous.text, text])
            result.append(Word(start, end, text, bool(getattr(seg, "words", None))))
    return result


def join(tokens):
    return re.sub(r"(?<=[\u3000-\u9fff]) (?=[\u3000-\u9fff])", "", " ".join(tokens))


def layout(group, measure, width):
    """Choose a balanced break and keep it fixed during word highlights."""

    if len(group) == 1 and not group[0].timed:
        group = [Word(group[0].start, group[0].end, t) for t in group[0].text.split()]

    def line(items):
        return join(w.text for w in items)

    single = measure(line(group))
    if single <= width or len(group) == 1:
        return 0, single
    options = []
    for i in range(1, len(group)):
        a, b = measure(line(group[:i])), measure(line(group[i:]))
        options.append((max(a, b), i))
    length, split = min(options)
    return split, length


def phrases(tokens, measure, width):
    """Minimize awkward breaks, especially one-word flashes after a long line."""
    costs = [0.0] * (len(tokens) + 1)
    cuts = {}
    for i in reversed(range(len(tokens))):
        options = []
        for stop in range(i + 1, min(len(tokens), i + 5) + 1):
            group = tokens[i:stop]
            last = group[-1]
            if len(group) > 1 and (not last.timed or not group[0].timed):
                break
            duration = last.end - group[0].start
            if len(group) > 1 and (
                duration > 240 or layout(group, measure, width)[1] > width
            ):
                break
            pause = stop == len(tokens) or tokens[stop].start - last.end >= 40
            terminal = re.search(r"[.!?\u3002\uff01\uff1f]$", last.text)
            penalty = 2 + (len(group) - 4) ** 2 * 0.22
            if duration < 40:
                penalty += 3
            if not pause and not terminal:
                if last.text.lower() in {
                    "di",
                    "ke",
                    "dan",
                    "yang",
                    "dari",
                    "the",
                    "a",
                    "to",
                }:
                    penalty += 2
                if last.text.endswith((",", ";", ":", "\uff0c")):
                    penalty -= 1.8
            options.append((costs[stop] + penalty, stop))
            if pause or terminal or not last.timed:
                break
        costs[i], cuts[i] = min(options)
    i = 0
    while i < len(tokens):
        yield tokens[i : cuts[i]]
        i = cuts[i]


def stamp(t, ass=False):
    minutes, cs = divmod(t, 6000)
    hours, minutes = divmod(minutes, 60)
    seconds = f"{minutes:02}:{cs // 100:02}"
    if ass:
        return f"{hours}:{seconds}.{cs % 100:02}"
    return f"{hours:02}:{seconds},{cs % 100:02}0"


def prepare_font(settings, work, size):
    from PIL import ImageFont

    folder = Path(settings.subtitle_fontsdir or ROOT / "fonts")
    if folder == Path("fonts"):
        folder = ROOT / "fonts"
    name = settings.subtitle_font
    if folder.resolve() == (ROOT / "fonts").resolve() and name in FONTS:
        folder = folder / FONTS[name] / "static"
        fonts = [folder / (name.replace(" ", "") + "-ExtraBold.ttf")]
        name += " ExtraBold"
    else:
        fonts = (
            sorted(
                p
                for p in folder.iterdir()
                if p.suffix.lower() in (".ttf", ".otf") and p.is_file()
            )
            if folder.is_dir()
            else []
        )
    if fonts:
        (work / "fonts").mkdir()
        for font in fonts:
            shutil.copyfile(font, work / "fonts" / font.name)
    fallback = ROOT / "fonts/Montserrat/static/Montserrat-ExtraBold.ttf"
    try:
        face = ImageFont.truetype(str(fonts[0] if fonts else fallback), size)
    except OSError:
        face = ImageFont.truetype(str(fallback), size)
    # libass scales the full ascender-to-descender height to the ASS font size.
    scale = size / sum(face.getmetrics())
    return (
        lambda text: face.getlength(text) * scale,
        ":fontsdir=fonts" if fonts else "",
        name,
    )


# Never let literal speech turn into ASS overrides or forced line breaks.
def decorate(word, active):
    text = word.text.translate(str.maketrans("\\{}", "＼｛｝"))
    if word is active:
        return r"{\1c&H42E2FF&}" + text + r"{\1c&HFFFFFF&}"
    return text


def write_captions(work, segments, settings, dimensions, duration):
    width, height = dimensions
    size = max(1, round(min(width, height) * SIZES[settings.subtitle_size]))
    measure, fontarg, family = prepare_font(settings, work, size)
    limit = max(1, round(duration * 100))
    max_width = width * 0.84
    groups = list(
        phrases(words(segments, limit), lru_cache(maxsize=512)(measure), max_width)
    )
    if not groups:
        raise ValueError("No speech detected. Disable captions to export.")
    center = settings.subtitle_location == "center"
    boxed = settings.subtitle_style == "box"
    outline = round(size * (0.095 if boxed else 0.056), 2)
    shadow = 0 if boxed else round(size * 0.038, 2)
    margin = 0 if center else round(height * (0.205 if height > width else 0.11))
    border = "&H300D0B0A" if boxed else "&H00141110"
    ass = [
        f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Clip,{family},{size},&H00FFFFFF,&H00FFFFFF,{border},&H80000000,-1,0,0,0,100,100,0,0,{3 if boxed else 1},{outline},{shadow},{5 if center else 2},0,0,{margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ]
    srt = []
    for index, group in enumerate(groups):
        start = group[0].start
        following = groups[index + 1][0].start if index + 1 < len(groups) else limit
        end = min(following, max(group[-1].end + 10, start + 45))
        if following - end < 18 and index + 1 < len(groups):
            end = following
        if not group[0].timed:
            end = min(following, group[0].end)
        if end <= start:
            continue
        split, length = layout(group, measure, max_width)
        timed = group[0].timed
        if not timed:
            group = [Word(start, end, t, False) for t in group[0].text.split()]
        resize = (
            rf"{{\fs{max(1, int(size * max_width / length))}}}"
            if length > max_width
            else ""
        )
        lines = [group[:split], group[split:]] if split else [group]
        plain = "\n".join(join(w.text for w in line) for line in lines)
        srt.append(f"{len(srt) + 1}\n{stamp(start)} --> {stamp(end)}\n{plain}\n\n")

        highlights = (
            group if timed and settings.subtitle_style == "highlight" else [None]
        )
        for i, active in enumerate(highlights):
            begin = active.start if active else start
            finish = min(end, group[i + 1].start) if i + 1 < len(highlights) else end
            if finish <= begin:
                continue
            text = r"\N".join(join(decorate(w, active) for w in line) for line in lines)
            ass.append(
                f"Dialogue: 0,{stamp(begin, True)},{stamp(finish, True)},Clip,,0,0,0,,{resize}{text}\n"
            )
    (work / "captions.srt").write_text("".join(srt), encoding="utf-8")
    (work / "captions.ass").write_text("".join(ass), encoding="utf-8")
    return "ass=captions.ass" + fontarg
