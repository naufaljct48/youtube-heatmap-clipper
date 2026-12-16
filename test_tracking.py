"""Offline regression tests for the AutoClip integration."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import autoframe
from autoframe.speaker_tracking import bind_speakers, cues_from_entries, frame_observed
from media_tools import ROOT
from render import Settings, render

DEMO = ROOT / "static/sample.mp4"


def samples(faces):
    return [
        {
            "offset": i,
            "t": i,
            "frontal": [
                {"x": x, "w": 0.09, "score": 0.95, "motion": m, "area": 800}
                for x, m in faces
            ],
            "turned": [],
            "wide": [],
        }
        for i in range(4)
    ]


class SpeakerTests(unittest.TestCase):
    def test_moving_mouth_wins_over_listener(self):
        points = frame_observed(samples([(0.23, 0), (0.77, 16)]), 0, 4, 0.316, [], {})
        self.assertGreater(points[0]["crop_x"], 0.8)
        self.assertEqual(points[0]["mode"], "crop")

    def test_group_that_does_not_fit(self):
        points = frame_observed(
            samples([(0.2, 0), (0.5, 10), (0.8, 0)]), 0, 4, 0.316, [], {}
        )
        self.assertEqual(points[0]["mode"], "fit")

    def test_transcript_speaker_binding(self):
        cues = cues_from_entries(
            [{"start": 0, "end": 2, "text": "[Guest] Good morning"}]
        )
        self.assertEqual(
            bind_speakers(samples([(0.25, 8), (0.72, 0)]), cues), {"Guest": 0.25}
        )

    def test_worker_failure_does_not_silently_export(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "autoframe.subprocess.run",
                return_value=subprocess.CompletedProcess([], 1, "", "native error"),
            ),
            self.assertRaisesRegex(RuntimeError, "YuNet worker failed"),
        ):
            autoframe.analyze(
                DEMO, 0, 2, {"width": 1280, "height": 720}, (720, 1280), Path(tmp)
            )

    def test_real_isolated_yunet_on_landscape(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = "cv2" in sys.modules
            result = render(DEMO, 1, 3, Settings(crop="speaker"), Path(tmp) / "out.mp4")
            track = result["tracking"]
            self.assertGreater(track["samples"], 0)
            self.assertEqual(track["face_samples"], 0)
            self.assertEqual(track["track"], [])
            self.assertEqual("cv2" in sys.modules, original)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["out.mp4"])

    def test_render_left_right_and_group(self):
        # Verify the crop follows clip-relative time even with a non-zero input seek.
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "split.mp4"
            output = Path(tmp) / "out.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=red:s=640x360:r=10:d=6,drawbox=x=320:y=0:w=320:h=360:color=blue:t=fill",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "2",
                    str(source),
                ],
                check=True,
            )
            track = [
                {"start": 0, "mode": "crop", "crop_x": 0},
                {"start": 1, "mode": "crop", "crop_x": 1, "ease": 0.45},
                {"start": 2, "mode": "fit", "crop_x": 0.5},
                {"start": 3, "mode": "crop", "crop_x": 0},
            ]
            with patch("autoframe.analyze", return_value={"track": track}):
                render(source, 1, 5, Settings(crop="speaker"), output)
            pixels = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-threads",
                    "2",
                    "-i",
                    str(output),
                    "-vf",
                    "fps=1,scale=1:1",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-",
                ]
            )
            self.assertEqual(len(pixels), 12)
            self.assertGreater(pixels[0], pixels[2] + 100)
            self.assertGreater(pixels[5], pixels[3] + 100)
            self.assertLess(abs(pixels[6] - pixels[8]), 50)
            self.assertGreater(pixels[9], pixels[11] + 100)
