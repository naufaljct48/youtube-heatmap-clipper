"""Invoke AutoClip-style framing without loading OpenCV in Flask or CLI."""

import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

from media_tools import ROOT, low_priority

from .geometry import CUT_EDGE

MODEL = Path(__file__).with_name("face_detection_yunet_2023mar.onnx")
MIN_SCORE = 0.72
MOTION_THRESHOLD = 4.0


def analyze(video, start, length, media, size, work, transcript=()):
    if not MODEL.is_file():
        raise RuntimeError("Missing YuNet model: " + MODEL.name)
    payload = {
        "video": str(video.resolve()),
        "start": start,
        "length": length,
        "source_size": [media["width"], media["height"]],
        "output_size": size,
        "transcript": transcript,
    }
    params = work / "tracking.json"
    params.write_text(json.dumps(payload), encoding="utf-8")
    cmd, priority = low_priority(
        [sys.executable, "-m", "autoframe.worker", str(params.resolve())]
    )
    env = {
        **os.environ,
        "OPENCV_LOG_LEVEL": "ERROR",
        "PYTHONUTF8": "1",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
    }
    try:
        proc = subprocess.run(
            cmd,
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(90, length * 5 + 30),
            env=env,
            check=False,
            **priority,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Face tracking timed out. Try a shorter clip.") from exc
    if proc.returncode:
        detail = proc.stderr.strip().splitlines()
        raise RuntimeError(
            "YuNet worker failed: "
            + (detail[-1][:240] if detail else str(proc.returncode))
        )
    return json.loads(proc.stdout)


def filters(track, size, cover, fit):
    """AutoClip crop expression and whole-frame fit, using additive steps to avoid deep nesting."""
    w, h = size
    if not track:
        return f"{cover},crop={w}:{h},setsar=1"
    x = str(track[0]["crop_x"])
    switches = []
    for prev, point in itertools.pairwise(track):
        t = max(0, round(point["start"] - CUT_EDGE, 3))
        delta = round(point["crop_x"] - prev["crop_x"], 6)
        ease = point.get("ease", 0)
        if delta:
            weight = f"clip((t-{t})/{ease},0,1)" if ease else f"gte(t,{t})"
            x += f"+({delta})*{weight}"
        if point["mode"] != prev["mode"]:
            switches.append(("+" if point["mode"] == "fit" else "-") + f"gte(t,{t})")
    crop = f"{cover},crop={w}:{h}:x='(iw-ow)*({x})':y=(ih-oh)/2,setsar=1"
    if all(p["mode"] != "fit" for p in track):
        return crop
    blur = (
        f"[bg]{cover},crop={w}:{h},gblur=sigma=30,eq=brightness=-0.15[base];"
        f"[fg]{fit}[front];[base][front]overlay=(W-w)/2:(H-h)/2,setsar=1"
    )
    if all(p["mode"] == "fit" for p in track):
        return "split[bg][fg];" + blur
    enable = str(int(track[0]["mode"] == "fit")) + "".join(switches)
    return f"split=3[c][bg][fg];[c]{crop}[cropped];{blur}[fitted];[cropped][fitted]overlay=0:0:enable='{enable}'"
