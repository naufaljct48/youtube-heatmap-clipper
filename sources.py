"""YouTube analysis and time ranges shared by the CLI and the web studio."""

import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlparse

from media_tools import configure_tools

MAX_CLIPS = 30


class DownloadTimeout(RuntimeError):
    """A slow or blocked network request should not stall every clip in a batch."""


def video_id(url):
    if not isinstance(url, str):
        raise TypeError("Invalid YouTube URL")
    url = url.strip()
    parsed = urlparse(url if "://" in url else "https://" + url)
    path = parsed.path.strip("/").split("/")
    key = ""
    if parsed.hostname in ("youtu.be", "www.youtu.be") and len(path) == 1:
        key = path[0]
    elif parsed.hostname in (
        "www.youtube.com",
        "youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "www.youtube-nocookie.com",
    ):
        if path == ["watch"]:
            key = parse_qs(parsed.query).get("v", [""])[0]
        elif len(path) == 2 and path[0] in ("shorts", "live", "embed"):
            key = path[1]
    if parsed.scheme not in ("https", "http") or not re.fullmatch(
        r"[\w-]{11}", key, re.ASCII
    ):
        raise ValueError("Invalid YouTube URL")
    return key


def number(raw):
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        raise TypeError("Invalid number")
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("Invalid number")
    return value


def seconds(raw):
    parts = str(raw).strip().split(":")
    if (
        len(parts) > 3
        or not all(re.fullmatch(r"\d+", p) for p in parts[:-1])
        or not re.fullmatch(r"\d+(\.\d+)?", parts[-1])
    ):
        raise ValueError("Use seconds, MM:SS or HH:MM:SS")
    result = number(parts[0])
    for part in parts[1:]:
        if number(part) >= 60:
            raise ValueError("Invalid time")
        result = result * 60 + number(part)
    return result


def limit(raw, low, high):
    n = number(raw)
    if not n.is_integer() or not low <= n <= high:
        raise ValueError(f"Expected an integer from {low} to {high}")
    return int(n)


def youtube(key, *options, timeout=90):
    configure_tools()
    downloading = "--skip-download" not in options
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--no-playlist",
        "--no-progress",
        "--socket-timeout",
        "30",
        "--retries",
        "8" if downloading else "2",
        "--extractor-retries",
        "3" if downloading else "2",
        "--fragment-retries",
        "8",
        "--concurrent-fragments",
        "1",
        "--file-access-retries",
        "8",
        "--retry-sleep",
        "file_access:linear=0.25:2:0.25",
        "--retry-sleep",
        "http:linear=1:5",
        "--retry-sleep",
        "fragment:linear=1:5",
        "--encoding",
        "utf-8",
    ]
    if shutil.which("node"):
        cmd.extend(["--js-runtimes", "node"])
    with subprocess.Popen(
        [*cmd, *options, "--", f"https://www.youtube.com/watch?v={key}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        start_new_session=os.name != "nt",
    ) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            # yt-dlp may be waiting on a child FFmpeg with an open pipe.
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                )
            else:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.kill()
            raise DownloadTimeout(
                "YouTube timed out. Try a local file or choose Full source in Heatmap settings."
            ) from exc
    if proc.returncode:
        message = stderr.strip().splitlines()
        raise RuntimeError(message[-1][:500] if message else "YouTube request failed")
    return stdout


@contextmanager
def prepare(source, info, mode, stage):
    """Share one native download per batch. Large videos default to sections."""
    if isinstance(source, Path) or mode == "sections":
        yield source
        return
    stage("download")
    with TemporaryDirectory() as folder:
        video = "bv[protocol=https][height<=1080]"
        audio = "ba[protocol=https]"
        muxed = "b[protocol=https][height<=1080]"
        if mode == "auto":
            # Keep a bounded transfer even for long sources. Avoid silent
            # downscaling to 360p on lengthy videos just to fit the budget.
            minimum = "[height>=720]" if info["duration"] > 900 else ""
            video += minimum + "[filesize<=448M]"
            audio += "[filesize<=64M]"
            muxed += minimum + "[filesize<=512M]"
        try:
            youtube(
                source,
                "-f",
                f"{video}[ext=mp4][vcodec^=avc]+{audio}[ext=m4a]/{video}+{audio}/{muxed}",
                "--merge-output-format",
                "mp4",
                "-o",
                str(Path(folder) / "input.%(ext)s"),
                timeout=900,
            )
        except RuntimeError as exc:
            if mode != "auto" or "Requested format is not available" not in str(exc):
                raise
            yield source
            return
        path = next(Path(folder).glob("input.*"), None)
        if not path or path.suffix == ".part":
            raise RuntimeError("Incomplete download")
        yield path


@lru_cache(maxsize=64)
def _metadata(key, window):
    raw = json.loads(youtube(key, "-J", "--skip-download", "--ignore-no-formats-error"))
    if raw.get("is_live") or not raw.get("duration"):
        raise ValueError("Video duration unavailable. Use a recorded video.")
    duration = number(raw["duration"])
    if duration <= 0:
        raise ValueError("Invalid video duration")
    points = []
    for marker in raw.get("heatmap") or []:
        try:
            start, end, score = map(
                number, (marker["start_time"], marker["end_time"], marker["value"])
            )
        except (KeyError, ValueError, TypeError):
            continue
        if 0 <= start < min(duration, end) and 0 <= score <= 1:
            points.append({"start": start, "end": min(duration, end), "score": score})
    chapters = []
    for chapter in raw.get("chapters") or []:
        try:
            start, end = number(chapter["start_time"]), number(chapter["end_time"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= start < min(duration, end):
            chapters.append(
                {
                    "start": start,
                    "end": min(duration, end),
                    "title": chapter.get("title") or "Chapter",
                }
            )
    return {
        "id": key,
        "manual_captions": list(raw.get("subtitles") or {}),
        "original_captions": [
            code
            for code in (raw.get("automatic_captions") or {})
            if code.endswith("-orig")
        ],
        "title": raw.get("title") or key,
        "uploader": raw.get("uploader"),
        "thumbnail": f"https://i.ytimg.com/vi/{key}/hqdefault.jpg",
        "duration": duration,
        "webpage_url": f"https://youtu.be/{key}",
        "heatmap": points,
        "chapters": chapters,
    }


def metadata(url):
    return _metadata(video_id(url), int(time.monotonic() // 900))


def suggest(info, padding=10, count=6):
    """Greedy suppression on the actual padded windows, in score order."""
    total = info["duration"]
    results = []
    for point in sorted(info["heatmap"], key=lambda p: -p["score"]):
        if point["score"] < 0.4:
            break
        center = (point["start"] + point["end"]) / 2
        length = min(total, 60, max(3, point["end"] - point["start"] + padding * 2))
        start = max(0, min(center - length / 2, total - length))
        end = start + length
        if any(
            start < s["start"] + s["duration"] and end > s["start"] for s in results
        ):
            continue
        results.append(
            {
                "start": round(start, 3),
                "duration": round(length, 3),
                "score": point["score"],
            }
        )
        if len(results) >= count:
            break
    if not results:
        for chapter in info["chapters"][:count]:
            length = min(60, chapter["end"] - chapter["start"])
            if length >= 1:
                results.append(
                    {
                        "start": chapter["start"],
                        "duration": length,
                        "title": chapter["title"],
                    }
                )
    return results


def targets(payload, info=None):
    items = payload.get("segments")
    if items is None and payload.get("mode") == "custom":
        items = [payload]
    if items is None:
        if info is None:
            raise ValueError("Select a time range")
        items = suggest(
            info,
            limit(payload.get("padding", 10), 0, 30),
            limit(payload.get("max_clips", 6), 1, MAX_CLIPS),
        )
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_CLIPS:
        raise ValueError("Select 1–30 clips, or set a manual time range")
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("Invalid segment")
        start = seconds(item.get("start"))
        end = (
            seconds(item["end"])
            if "end" in item
            else start + number(item.get("duration"))
        )
        if (
            not 0 <= start < end
            or end - start < 0.999
            or (info and end > info["duration"] + 0.01)
        ):
            raise ValueError("Select at least 1 second within the video")
        result.append((start, end))
    return result
