"""Job-local FFmpeg pipeline. All user-supplied media is staged under a private directory."""

import json
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import autoframe
from media_tools import INPUT, THREADS, input_args, low_priority, output_args
from sources import number, youtube
from subtitles import SIZES, STYLES, write_captions

RATIOS = {
    "9:16": (720, 1280),
    "1:1": (720, 720),
    "16:9": (1280, 720),
    "4:5": (720, 900),
    "original": None,
}
CROPS = ("default", "speaker", "fit", "blur", "split_left", "split_right")
MODELS = (
    "tiny",
    "base",
    "small",
    "medium",
    "large-v1",
    "large-v2",
    "large-v3",
    "large-v3-turbo",
)


@dataclass(frozen=True)
class Settings:
    ratio: str = "9:16"
    crop: str = "default"
    resolution: str = "720"
    normalize: bool = False
    subtitle: bool = False
    subtitle_source: str = "auto"
    subtitle_srt: str = ""
    vocabulary: str = ""
    whisper_model: str = "small"
    language: str = "id"
    subtitle_location: str = "bottom"
    subtitle_font: str = "Montserrat"
    subtitle_style: str = "highlight"
    subtitle_size: str = "medium"
    subtitle_fontsdir: str = "fonts"

    def __post_init__(self):
        for field, choices in (
            ("ratio", RATIOS),
            ("crop", CROPS),
            ("resolution", ("720", "1080")),
            ("whisper_model", MODELS),
            ("subtitle_source", ("auto", "youtube", "whisper", "srt")),
            ("subtitle_style", STYLES),
            ("subtitle_size", SIZES),
            ("subtitle_location", ("center", "bottom")),
            ("language", ("auto", "id", "en", "ja", "ko", "zh", "es", "fr", "de")),
        ):
            value = getattr(self, field)
            if not isinstance(value, str) or value not in choices:
                raise ValueError(f"Invalid {field}")
        if not isinstance(self.subtitle, bool) or not isinstance(self.normalize, bool):
            raise TypeError("Invalid switch")
        if not isinstance(self.vocabulary, str) or len(self.vocabulary) > 400:
            raise ValueError("Vocabulary must be at most 400 characters")
        if not isinstance(self.subtitle_srt, str) or len(self.subtitle_srt) > 2_000_000:
            raise ValueError("Invalid SRT file")
        if not isinstance(self.subtitle_font, str) or not re.fullmatch(
            r"[\w .-]{1,70}", self.subtitle_font
        ):
            raise ValueError("Invalid font")
        if self.crop == "speaker" and self.ratio in ("16:9", "original"):
            raise ValueError("Speaker tracking requires portrait or square")
        if self.crop.startswith("split") and self.ratio in ("16:9", "original"):
            raise ValueError("Facecam requires portrait or square")
        if self.ratio == "original" and self.crop != "default":
            raise ValueError("Original keeps source framing")

    @property
    def size(self):
        base = RATIOS[self.ratio]
        return tuple(n * int(self.resolution) // 720 for n in base) if base else None


def execute(cmd, cwd=None, timeout=1800):
    cmd, priority = low_priority(cmd)
    proc = subprocess.run(
        cmd,
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
        timeout=timeout,
        **priority,
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip()[-600:] or "FFmpeg failed")
    return proc.stdout


def probe(path):
    data = json.loads(
        execute(
            [
                "ffprobe",
                "-v",
                "error",
                *INPUT,
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height:stream_disposition=attached_pic",
                "-of",
                "json",
                str(path),
            ],
            timeout=30,
        )
    )
    streams = data.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s["codec_type"] == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if not video:
        raise ValueError("No video stream")
    return {
        "width": video["width"],
        "height": video["height"],
        "codec": video["codec_name"],
        "audio": any(s["codec_type"] == "audio" for s in streams),
        "duration": number(data["format"].get("duration")),
    }


def framing(settings, track=None):
    if not settings.size:
        return "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    w, h = settings.size
    cover = f"scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2"
    fit = f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2"
    if settings.crop == "speaker":
        return autoframe.filters(track, settings.size, cover, fit)
    if settings.crop == "fit":
        return f"{fit},pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    if settings.crop == "blur":
        return (
            f"split[bg][fg];[bg]{cover},crop={w}:{h},gblur=sigma=30,eq=brightness=-0.15[base];"
            f"[fg]{fit}[front];[base][front]overlay=(W-w)/2:(H-h)/2,setsar=1"
        )
    if settings.crop.startswith("split"):
        bottom = h // 8 * 2
        x = "0" if settings.crop == "split_left" else "iw-ow"
        return (
            f"{cover},split[a][b];[a]crop={w}:{h - bottom}:(iw-ow)/2:(ih-{h})/2[top];"
            f"[b]crop={w}:{bottom}:{x}:ih-oh[cam];[top][cam]vstack,setsar=1"
        )
    return f"{cover},crop={w}:{h},setsar=1"


@lru_cache(maxsize=1)
def model(name):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise ValueError(
            "No matching captions. Install requirements-subtitles.txt or import SRT."
        ) from exc

    return WhisperModel(
        name, device="cpu", compute_type="int8", cpu_threads=int(THREADS)
    )


def transcribe(work, settings, stage):
    stage("subtitle_model_load")
    whisper = model(settings.whisper_model)
    stage("subtitle_transcribe")
    language = None if settings.language == "auto" else settings.language
    segments, _ = whisper.transcribe(
        str(work / "speech.wav"),
        language=language,
        vad_filter=True,
        word_timestamps=True,
        condition_on_previous_text=False,
        initial_prompt=settings.vocabulary.strip() or None,
    )
    return list(segments)


def render(
    source, start, end, settings, output, stage=lambda name: None, *, track=None
):
    """A Path is local video. A string is a validated YouTube ID."""
    length = end - start
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        work = Path(temp)
        if isinstance(source, str):
            stage("download")
            youtube(
                source,
                "--download-sections",
                f"*{start:.3f}-{end:.3f}",
                "--force-keyframes-at-cuts",
                "--downloader-args",
                f"ffmpeg_i:-rw_timeout 20000000 -threads {THREADS}",
                "--downloader-args",
                f"ffmpeg_o:-threads {THREADS}",
                "-f",
                "bv[protocol=https][height<=1080]+ba[protocol=https]/b[protocol=https]/bv[height<=1080]+ba/b",
                "-o",
                str(work / "source.%(ext)s"),
                timeout=max(120, min(900, round(length * 4))),
            )
            source = next(work.glob("source.*"), None)
            if not source:
                raise RuntimeError("Download failed")
            start = 0
        stage("probe")
        media = probe(source)
        # YouTube may report the duration rounded up to the next whole second.
        if start + length > media["duration"] + 1 or start >= media["duration"]:
            raise ValueError("Source shorter than requested clip")
        length = min(length, media["duration"] - start)
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            *input_args(),
            "-ss",
            str(start),
            "-i",
            str(source.resolve()),
            "-t",
            str(length),
        ]
        transcript = []
        subtitle_filter = ""
        tracking = None
        if settings.subtitle:
            if track and track.cues:
                segments = track.cues
                origin = track.name
            else:
                if settings.subtitle_source in ("youtube", "srt"):
                    raise ValueError("No captions in this clip. Check subtitle times.")
                if not media["audio"]:
                    raise ValueError("Captions require audio or SRT")
                execute([*cmd, "-vn", "-ac", "1", "-ar", "16000", "speech.wav"], work)
                segments = transcribe(work, settings, stage)
                origin = "Whisper · " + settings.whisper_model
            transcript = [
                {"start": s.start, "end": s.end, "text": s.text.strip()}
                for s in segments
                if s.text.strip()
            ]
            size = settings.size or (media["width"] // 2 * 2, media["height"] // 2 * 2)
            subtitle_filter = write_captions(work, segments, settings, size, length)
        if settings.crop == "speaker":
            stage("tracking")
            tracking = autoframe.analyze(
                source, start, length, media, settings.size, work, transcript
            )
        graph = framing(settings, tracking["track"] if tracking else None)
        if subtitle_filter:
            graph += "," + subtitle_filter
        stage("render")
        audio = (
            ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000"]
            if settings.normalize and media["audio"]
            else []
        )
        execute(
            [
                *cmd,
                "-filter_complex",
                f"[0:V:0]{graph}[v]",
                "-map",
                "[v]",
                "-map",
                "0:a:0?",
                "-c:v",
                "libx264",
                *output_args(),
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                *audio,
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-movflags",
                "+faststart",
                "out.mp4",
            ],
            work,
        )
        stage("verify")
        result = probe(work / "out.mp4")
        if (
            result["codec"] != "h264"
            or result["audio"] != media["audio"]
            or abs(result["duration"] - length) > 0.5
            or (settings.size and (result["width"], result["height"]) != settings.size)
        ):
            raise RuntimeError("Output verification failed")
        if tracking is not None:
            result["tracking"] = tracking
        if settings.subtitle:
            result["caption_source"] = origin
            (work / "captions.srt").replace(output.with_suffix(".srt"))
            result["srt"] = output.with_suffix(".srt").name
        (work / "out.mp4").replace(output)
        return dict(result, name=output.name, size=output.stat().st_size)
