"""Interactive and noninteractive entry point for the shared clipper."""

import argparse
import subprocess
import sys
import uuid
from pathlib import Path

from media_tools import check_tools
from render import CROPS, RATIOS, Settings, probe, render
from sources import DownloadTimeout, metadata, prepare, targets
from subtitles import SIZES, STYLES
from transcript import source_track, trim


def main():
    parser = argparse.ArgumentParser(prog="yt-heatmap-clipper")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--url")
    source.add_argument("--file", type=Path)
    parser.add_argument(
        "--download-mode", choices=["auto", "full", "sections"], default="auto"
    )
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--max-clips", default=10)
    parser.add_argument("--padding", default=10)
    parser.add_argument("--crop", choices=CROPS)
    parser.add_argument("--ratio", choices=RATIOS, default="9:16")
    parser.add_argument("--resolution", choices=["720", "1080"], default="720")
    parser.add_argument("--normalize", action="store_true")
    parser.add_argument("--subtitle", choices=["y", "n"])
    parser.add_argument(
        "--subtitle-source", choices=("auto", "youtube", "whisper"), default="auto"
    )
    parser.add_argument(
        "--srt", type=Path, help="Subtitle track on the original source timeline"
    )
    parser.add_argument(
        "--vocabulary", default="", help="Names and specialist terms for Whisper"
    )
    parser.add_argument("--subtitle-font", default="Montserrat")
    parser.add_argument("--subtitle-style", choices=STYLES, default="highlight")
    parser.add_argument("--subtitle-size", choices=SIZES, default="medium")
    parser.add_argument("--subtitle-location", default="bottom")
    parser.add_argument("--subtitle-fontsdir", default="fonts")
    parser.add_argument("--language", default="id")
    parser.add_argument("--whisper-model", default="small")
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--no-update-ytdlp", action="store_true", help=argparse.SUPPRESS
    )
    args = parser.parse_args()
    check_tools()
    if args.check:
        from importlib.metadata import version

        import yt_dlp.version

        print(
            subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0],
            "OpenCV",
            version("opencv-python-headless"),
            "Flask",
            version("flask"),
            "and yt-dlp",
            yt_dlp.version.__version__,
            "OK",
        )
        return 0
    if args.file or args.start is not None or args.end is not None:
        args.mode = "custom"
        targets(vars(args))
    if not args.file and not args.url:
        args.url = input("YouTube URL: ")
    if not args.crop:
        mapping = {"1": "default", "2": "split_left", "3": "split_right"}
        choice = (
            input(
                "1. Center  2. Split left  3. Split right  4. Fit  5. Blur  6. Follow speaker [1]: "
            )
            or "1"
        )
        args.crop = {**mapping, "4": "fit", "5": "blur", "6": "speaker"}.get(
            choice, choice
        )
    if not args.subtitle and not args.srt:
        args.subtitle = input("Auto subtitles? [y/N] ").lower()
    opts = Settings(
        ratio=args.ratio,
        crop=args.crop,
        resolution=args.resolution,
        normalize=args.normalize,
        subtitle=args.subtitle in ("y", "yes") or bool(args.srt),
        subtitle_source="srt" if args.srt else args.subtitle_source,
        subtitle_srt=args.srt.read_text(encoding="utf-8-sig") if args.srt else "",
        vocabulary=args.vocabulary,
        whisper_model=args.whisper_model,
        language=args.language,
        subtitle_location=args.subtitle_location,
        subtitle_font=args.subtitle_font,
        subtitle_size=args.subtitle_size,
        subtitle_style=args.subtitle_style,
        subtitle_fontsdir=args.subtitle_fontsdir,
    )
    info = probe(args.file) if args.file else metadata(args.url)
    segments = targets(vars(args), info)
    track = source_track(info, opts, print)
    directory = Path("clips") / uuid.uuid4().hex[:12]
    success = 0
    with prepare(args.file or info["id"], info, args.download_mode, print) as source:
        for i, (start, end) in enumerate(segments, 1):
            path = directory / f"clip_{i}.mp4"
            print(path, start, end)
            try:
                result = render(
                    source, start, end, opts, path, print, track=trim(track, start, end)
                )
                if result.get("caption_source"):
                    print(result["caption_source"])
                if tracking := result.get("tracking"):
                    print(
                        f"YuNet: {tracking['face_samples']}/{tracking['samples']} samples with faces, {tracking['switches']} framing changes"
                    )
                success += 1
            except Exception as exc:  # noqa: BLE001 - report third-party errors per clip
                print(exc, file=sys.stderr)
                if isinstance(exc, DownloadTimeout):
                    break
    print(f"{success}/{len(segments)} saved to {directory}")
    return int(success != len(segments))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TypeError, OSError, RuntimeError, ImportError) as exc:
        sys.exit(str(exc))
