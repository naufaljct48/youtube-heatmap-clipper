"""Project-local FFmpeg discovery and conservative AutoClip-style resource limits."""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FFMPEG_DIR = ROOT / ".cache" / "ffmpeg"
THREADS = str(min(2, max(1, (os.cpu_count() or 4) // 4)))
INPUT = [
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,matroska,webm,avi,mpegts,mp4",
]


def configure_tools():
    folder = None
    if os.name == "nt" and all(
        (FFMPEG_DIR / name).is_file() for name in ("ffmpeg.exe", "ffprobe.exe")
    ):
        folder = FFMPEG_DIR
    elif not shutil.which("ffmpeg") and os.getenv("LOCALAPPDATA"):
        packages = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WinGet/Packages"
        folder = next(
            (p.parent for p in packages.glob("Gyan.FFmpeg_*/**/bin/ffmpeg.exe")), None
        )
    if folder and os.environ.get("PATH", "").split(os.pathsep)[0] != str(folder):
        os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


def check_tools():
    for name in ("ffmpeg", "ffprobe"):
        if not shutil.which(name):
            raise RuntimeError(f"{name} missing. Install FFmpeg and restart.")


def input_args():
    return [
        "-filter_complex_threads",
        THREADS,
        "-filter_threads",
        THREADS,
        "-threads",
        THREADS,
        *INPUT,
    ]


def output_args():
    return ["-threads", THREADS]


def low_priority(cmd):
    if os.name == "nt":
        return cmd, {
            "creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS
            | subprocess.CREATE_NO_WINDOW
        }
    return (["nice", "-n", "10", *cmd] if shutil.which("nice") else cmd), {}


configure_tools()
