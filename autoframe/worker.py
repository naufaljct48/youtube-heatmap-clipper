"""Isolated YuNet worker. All times in the returned track are clip-relative.

Scan/shot orchestration adapted from AutoClip's framing_parts/pipeline.py (MIT).
"""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2

from . import detection as detect
from .geometry import merge_points, window_fraction
from .speaker_tracking import (
    _dominant_talker,
    bind_speakers,
    cues_from_entries,
    frame_observed,
)


def scan(video, start, length, source_size, output_size, transcript, folder):
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    fraction = window_fraction(*source_size, *output_size)
    cuts = detect.detect_cuts(video, start, length)
    shots = []
    observations = []
    faces = 0
    for i, (a, b) in enumerate(detect.split_shots(length, cuts)):
        samples = []
        times = [start + at for at in detect.sample_offsets(a, b)]
        with TemporaryDirectory(dir=folder) as scratch:
            for at, pair in detect._grab_shot(
                video, start + a, start + b, times, Path(scratch), str(i)
            ):
                if not pair:
                    continue
                sample = detect._observe_pair(pair)
                if sample is None:
                    continue
                if sample["frontal"] or sample["turned"] or sample["wide"]:
                    faces += 1
                sample.update(t=at - start, offset=at - start - a)
                samples.append(sample)
                observations.append(sample)
        shots.append((a, b, samples))
    if not observations:
        raise RuntimeError("Unable to decode video samples")
    cues = cues_from_entries(transcript)
    binding = bind_speakers(observations, cues)
    dominant = None if binding else _dominant_talker(observations, fraction)
    points = []
    for a, b, samples in shots:
        points.extend(
            frame_observed(samples, a, b - a, fraction, cues, binding, dominant)
        )
    track = merge_points(points) if faces else []
    return {
        "track": track,
        "shots": len(shots),
        "samples": len(observations),
        "face_samples": faces,
        "switches": max(0, len(track) - 1),
        "fit_shots": sum(p["mode"] == "fit" for p in track),
    }


if __name__ == "__main__":
    input_path = Path(sys.argv[1])
    params = json.loads(input_path.read_text(encoding="utf-8"))
    result = scan(folder=input_path.parent, **params)
    print(json.dumps(result, allow_nan=False))
