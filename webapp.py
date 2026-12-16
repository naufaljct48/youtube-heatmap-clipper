import json
import os
import re
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from flask import Flask, jsonify, render_template, request, send_from_directory

from clip_details import describe
from media_tools import ROOT, check_tools, input_args, low_priority
from render import Settings, probe, render
from sources import (
    MAX_CLIPS,
    DownloadTimeout,
    limit,
    metadata,
    prepare,
    suggest,
    targets,
    video_id,
)
from transcript import apply_edits, review_rows, source_track, trim

app = Flask(__name__)
app.config.update(
    TEMPLATES_AUTO_RELOAD=True,
    MAX_CONTENT_LENGTH=2 * 1024**3,
    TRUSTED_HOSTS=["localhost", "127.0.0.1", "[::1]"],
)
CLIPS = ROOT / "clips"
JOB_ID = re.compile(r"[a-f0-9]{12}")
pool = ThreadPoolExecutor(max_workers=1)
lock = threading.Lock()
jobs = {}


def now():
    return int(time.time() * 1000)


def message(exc):
    return re.sub(r"https?://\S+", "[URL]", str(exc))[:600]


def patch(key, **data):
    with lock:
        jobs[key].update(data)


def run_job(key, source, payload, settings, upload):
    outputs = []
    failures = []
    status = "error"
    error = None
    directory = CLIPS / key
    try:
        patch(key, status="running", stage="probe")
        directory.mkdir(parents=True, exist_ok=True)
        if isinstance(source, Path):
            info = probe(source)
        else:
            info = metadata(payload["url"])
            patch(key, title=info["title"])
        ranges = targets(payload, info)
        patch(key, total=len(ranges))

        def stage(name):
            patch(key, stage=name)

        requested = payload.get("segments") or []
        corrections = [item.get("caption_edits") for item in requested]
        track = source_track(info, settings, stage, required=any(corrections))
        with prepare(
            source, info, payload.get("download_mode", "auto"), stage
        ) as prepared:
            for i, (start, end) in enumerate(ranges, 1):
                patch(key, current=i)
                try:
                    output = render(
                        prepared,
                        start,
                        end,
                        settings,
                        directory / f"clip_{i}.mp4",
                        stage,
                        track=apply_edits(
                            trim(track, start, end),
                            corrections[i - 1] if corrections else None,
                        ),
                    )
                    outputs.append(dict(output, start=start, end=end))
                    if requested and requested[i - 1].get("title"):
                        outputs[-1]["title"] = requested[i - 1]["title"].strip()
                except Exception as exc:  # noqa: BLE001 - isolate third-party failures per clip
                    failures.append(f"#{i} · {message(exc)}")
                    if isinstance(exc, DownloadTimeout):
                        patch(key, logs=failures.copy(), done=i)
                        break
                patch(
                    key,
                    outputs=outputs.copy(),
                    done=i,
                    success=len(outputs),
                    logs=failures.copy(),
                )
        status = "done" if not failures else "partial" if outputs else "error"
        error = failures[0] if failures else None
    except Exception as exc:  # noqa: BLE001 - record unexpected failures in the worker
        error = message(exc)
    finally:
        if upload:
            upload.cleanup()
        with lock:
            job = jobs[key]
            job.update(status=status, error=error, finished_at=now(), stage="")
            try:
                (directory / "job.json").write_text(json.dumps(job), encoding="utf-8")
            except OSError:
                app.logger.exception("Could not persist export history")
            # Completed jobs remain available on disk.
            if len(jobs) > 50:
                oldest = next(k for k, j in jobs.items() if j.get("finished_at"))
                del jobs[oldest]


def read_job(key):
    if not JOB_ID.fullmatch(key):
        return None
    with lock:
        if key in jobs:
            return jobs[key].copy()
    try:
        return json.loads((CLIPS / key / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/assets/fonts/<path:filename>")
def serve_font(filename):
    return send_from_directory(ROOT / "fonts", filename)


@app.get("/api/health")
def health():
    try:
        check_tools()
        error = None
    except RuntimeError as exc:
        error = str(exc)
    return jsonify(
        ok=not error, error=error, whisper=find_spec("faster_whisper") is not None
    )


@app.errorhandler(413)
def oversized(_):
    return jsonify(ok=False, error="Upload exceeds 2 GB"), 413


def json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise TypeError("Expected a JSON object")
    return data


@app.post("/api/preview")
@app.post("/api/scan")
def scan():
    try:
        data = json_body()
        padding = limit(data.get("padding", 10), 0, 30)
        count = limit(data.get("max_clips", 6), 1, MAX_CLIPS)
        info = metadata(data.get("url"))
        return jsonify(
            ok=True,
            preview=info,
            video_id=info["id"],
            duration=info["duration"],
            segments=suggest(info, padding, count),
        )
    except (ValueError, TypeError, RuntimeError, OSError) as exc:
        return jsonify(ok=False, error=message(exc)), 400


@app.post("/api/clip-details")
def clip_details():
    """Optional enrichment runs separately so captions never block the timeline."""
    try:
        data = json_body()
        info = metadata(data.get("url"))
        ranges = targets(data, info)
        track = source_track(info, Settings(subtitle=True, language="auto"))
        return jsonify(ok=True, details=[describe(track, a, b) for a, b in ranges])
    except (ValueError, TypeError, RuntimeError, OSError) as exc:
        return jsonify(ok=False, error=message(exc)), 400


def options(data):
    args = {f.name: data[f.name] for f in fields(Settings) if f.name in data}
    # Arbitrary host paths are CLI-only.
    folder = args.get("subtitle_fontsdir") or "fonts"
    if not isinstance(folder, str) or not (ROOT / folder).resolve().is_relative_to(
        ROOT / "fonts"
    ):
        raise ValueError("Choose a folder inside fonts/")
    args["subtitle_fontsdir"] = str((ROOT / folder).resolve())
    settings = Settings(**args)
    if (
        settings.subtitle
        and settings.subtitle_source == "whisper"
        and not find_spec("faster_whisper")
    ):
        raise ValueError("Install requirements-subtitles.txt first")
    return settings


@app.post("/api/transcript")
def transcript_preview():
    try:
        data = json_body()
        settings = options(data)
        if not settings.subtitle or settings.subtitle_source == "whisper":
            raise ValueError("Choose YouTube or SRT to review captions")
        info = {} if settings.subtitle_source == "srt" else metadata(data.get("url"))
        ranges = targets(data, info or None)
        track = source_track(info, settings, required=True)
        return jsonify(
            ok=True,
            source=track.name,
            clips=[review_rows(trim(track, a, b)) for a, b in ranges],
        )
    except (TypeError, ValueError, RuntimeError, OSError) as exc:
        return jsonify(ok=False, error=message(exc)), 400


@app.post("/api/clip")
def clip():
    upload = None
    try:
        check_tools()
        if request.mimetype == "multipart/form-data":
            if request.headers.get("X-Clipper") != "studio":
                raise ValueError("Use the local editor to upload a file")
            data = json.loads(request.form.get("settings", ""))
            if not isinstance(data, dict) or "video" not in request.files:
                raise ValueError("Missing video or settings")
            video = request.files["video"]
            title = Path(video.filename or "video").name[:200]
            upload = TemporaryDirectory(ignore_cleanup_errors=True)
            source = Path(upload.name) / "input"
            video.save(source)
        else:
            data = json_body()
            if data.get("demo") is True:
                title = "Alpine Sunset"
                source = ROOT / "static/sample.mp4"
            else:
                source = video_id(data.get("url"))
                title = source
        if data.get("download_mode", "auto") not in ("auto", "full", "sections"):
            raise ValueError("Invalid download mode")
        settings = options(data)
        if (
            "segments" in data
            or data.get("mode") == "custom"
            or isinstance(source, Path)
        ):
            targets(data)
            for item in data.get("segments") or []:
                clip_title = item.get("title", "")
                if not isinstance(clip_title, str) or len(clip_title) > 120:
                    raise ValueError("Invalid clip title")
        else:
            limit(data.get("padding", 10), 0, 30)
            limit(data.get("max_clips", 6), 1, MAX_CLIPS)
        key = uuid.uuid4().hex[:12]
        with lock:
            if sum(not j.get("finished_at") for j in jobs.values()) >= 8:
                raise ValueError("Queue full")
            jobs[key] = {
                "id": key,
                "status": "queued",
                "title": title,
                "ratio": settings.ratio,
                "created_at": now(),
                "total": 0,
                "current": 0,
                "success": 0,
                "done": 0,
                "stage": "",
                "logs": [],
                "outputs": [],
                "error": None,
            }
        pool.submit(run_job, key, source, data, settings, upload)
        upload = None
        return jsonify(ok=True, job_id=key)
    except (TypeError, ValueError, RuntimeError, OSError) as exc:
        return jsonify(ok=False, error=message(exc)), 400
    finally:
        if upload:
            upload.cleanup()


@app.get("/api/jobs")
def history():
    with lock:
        keys = set(jobs)
    paths = sorted(
        CLIPS.glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    keys.update(p.parent.name for p in paths[:30])
    items = [job for key in keys if (job := read_job(key))]
    return jsonify(
        ok=True, jobs=sorted(items, key=lambda j: j["created_at"], reverse=True)[:30]
    )


@app.get("/api/job/<key>")
def job(key):
    item = read_job(key)
    if not item:
        return jsonify(ok=False, error="Job not found"), 404
    return jsonify(ok=True, job=item)


poster_lock = threading.Lock()


@lru_cache(maxsize=64)
def poster_frame(path, modified):
    # Decode one small still from the finished MP4, also for exports made before previews.
    command, priority = low_priority(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            *input_args(),
            "-ss",
            "0.5",
            "-i",
            str(path),
            "-an",
            "-frames:v",
            "1",
            "-vf",
            "scale=600:600:force_original_aspect_ratio=decrease",
            "-c:v",
            "mjpeg",
            "-threads",
            "1",
            "-q:v",
            "4",
            "-f",
            "image2pipe",
            "pipe:1",
        ]
    )
    data = subprocess.run(
        command, check=True, capture_output=True, timeout=10, **priority
    ).stdout
    if not data:
        raise ValueError("No preview frame")
    return data


@app.get("/clips/<key>/<filename>/poster.jpg")
def serve_poster(key, filename):
    if not JOB_ID.fullmatch(key) or not re.fullmatch(r"clip_\d+\.mp4", filename):
        return "", 404
    path = CLIPS / key / filename
    try:
        if not path.is_file() or not path.resolve().is_relative_to(CLIPS.resolve()):
            return "", 404
        # Scrolling through several jobs should not start parallel FFmpeg processes.
        with poster_lock:
            data = poster_frame(path, path.stat().st_mtime_ns)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "", 404
    response = app.response_class(data, mimetype="image/jpeg")
    response.cache_control.private = True
    response.cache_control.max_age = 3600
    return response


@app.get("/clips/<key>/<path:filename>")
def serve_clip(key, filename):
    if not JOB_ID.fullmatch(key) or not re.fullmatch(r"clip_\d+\.(mp4|srt)", filename):
        return jsonify(ok=False, error="Clip not found"), 404
    return send_from_directory(
        CLIPS / key, filename, as_attachment=request.args.get("preview") != "1"
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=os.environ.get("YHC_DEBUG") == "1")
