"""Offline regression and real media tests. No access to user clips or YouTube."""

import io
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import render
import sources
import webapp
from media_tools import ROOT
from transcript import Cue, Track

DEMO = ROOT / "static/sample.mp4"
KEY = "YE7VzlLtp-4"


class SelectionTests(unittest.TestCase):
    def test_canonical_id(self):
        for base in [
            "youtu.be/",
            "www.youtube.com/watch?v=",
            "https://m.youtube.com/shorts/",
            "https://youtube.com/live/",
        ]:
            self.assertEqual(sources.video_id(base + KEY), KEY)
        for invalid in [
            "file:///video",
            "https://example.com/" + KEY,
            "youtu.be/bad",
            "--help",
            42,
        ]:
            with self.assertRaises((ValueError, TypeError)):
                sources.video_id(invalid)

    def test_cache_and_suppression(self):
        info = {
            "duration": 80,
            "heatmap": [
                {"start_time": t, "end_time": t + 2, "value": v}
                for t, v in [(0, 0.5), (2, 0.9), (36, 0.3), (78, 1), (79, None)]
            ],
        }
        sources._metadata.cache_clear()
        self.addCleanup(sources._metadata.cache_clear)
        with patch("sources.youtube", return_value=json.dumps(info)) as get:
            result = sources.metadata("youtu.be/" + KEY)
            sources.metadata("www.youtube.com/watch?v=" + KEY)
            self.assertEqual(get.call_count, 1)
        self.assertEqual([s["start"] for s in sources.suggest(result)], [58, 0])
        self.assertEqual(len(sources.suggest(result, count=1)), 1)

    def test_chapters_without_heatmap(self):
        info = {
            "duration": 99,
            "heatmap": [],
            "chapters": [{"start": 10, "end": 99, "title": "Intro"}],
        }
        self.assertEqual(sources.targets({}, info), [(10, 70)])
        info["chapters"] = []
        with self.assertRaises(ValueError):
            sources.targets({}, info)

    def test_custom_never_padded(self):
        self.assertEqual(
            sources.targets(
                {"mode": "custom", "start": "01:05.5", "end": "1:08", "padding": 20}
            ),
            [(65.5, 68)],
        )
        self.assertEqual(
            sources.targets({"segments": [{"start": 1, "duration": 2}]}), [(1, 3)]
        )
        self.assertEqual(sources.seconds("1:00:00"), 3600)
        for end in ["nan", "inf", "11", "1:60", "0.25", -2, None]:
            with self.assertRaises(ValueError):
                sources.targets(
                    {"mode": "custom", "start": 0, "end": end}, {"duration": 10}
                )

    def test_native_download_shared_and_disposed(self):
        def download(key, *args, **kwargs):
            self.assertEqual(key, KEY)
            Path(args[-1].replace("%(ext)s", "mp4")).touch()

        with patch("sources.youtube", side_effect=download) as get:
            with sources.prepare(KEY, {"duration": 60}, "auto", lambda _: None) as path:
                self.assertTrue(path.exists())
            self.assertFalse(path.exists())
            with sources.prepare(
                KEY, {"duration": 3600}, "sections", lambda _: None
            ) as source:
                self.assertEqual(source, KEY)
            self.assertEqual(get.call_count, 1)

    def test_auto_falls_back_to_sections_when_no_suitable_file(self):
        with (
            patch(
                "sources.youtube",
                side_effect=RuntimeError("Requested format is not available"),
            ),
            sources.prepare(KEY, {"duration": 3600}, "auto", lambda _: None) as source,
        ):
            self.assertEqual(source, KEY)


class WebTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for name, value in [("CLIPS", Path(temp.name)), ("jobs", {})]:
            swap = patch.object(webapp, name, value)
            swap.start()
            self.addCleanup(swap.stop)
        self.client = webapp.app.test_client()
        self.data = {"demo": True, "segments": [{"start": 1, "end": 2.5}]}

    def wait(self, key):
        for _ in range(300):
            job = self.client.get("/api/job/" + key).json["job"]
            if job.get("finished_at"):
                return job
            time.sleep(0.05)
        self.fail("Job timeout")

    def test_validation(self):
        for bad in [
            {"ratio": "oops"},
            {"segments": []},
            {"segments": self.data["segments"] * 31},
            {"subtitle_fontsdir": ".."},
            {"subtitle_font": "Arial',scale="},
            {"whisper_model": "../bad"},
            {"subtitle_source": "anything"},
            {"vocabulary": "a" * 401},
            {"segments": [{"start": 0, "end": 5, "title": "x" * 121}]},
        ]:
            response = self.client.post("/api/clip", json={**self.data, **bad})
            self.assertEqual(response.status_code, 400, bad)
        self.assertEqual(
            self.client.post("/api/preview", json={"url": "--help"}).status_code, 400
        )
        self.assertEqual(self.client.get("/clips/../run.py").status_code, 404)
        self.assertEqual(
            self.client.get("/clips/123456789abc/job.json").status_code, 404
        )
        self.assertEqual(
            self.client.get("/clips/123456789abc/../run.py").status_code, 404
        )

    def test_clip_details_respect_ranges_and_quotes(self):
        track = Track(
            "YT",
            (
                Cue(0, 1, "[musik]"),
                Cue(1, 3, "“Jam berapa kereta berangkat?”"),
                Cue(3, 6, "Kereta terakhir berangkat jam sembilan malam."),
                Cue(9, 12, "Menanam cabai di halaman rumah."),
            ),
        )
        request = {
            "url": "https://youtu.be/" + KEY,
            "segments": [{"start": 0, "end": 6}, {"start": 8, "end": 14}],
        }
        with (
            patch("webapp.metadata", return_value={"duration": 14}),
            patch("webapp.source_track", return_value=track),
        ):
            first, second = self.client.post("/api/clip-details", json=request).json[
                "details"
            ]
            self.assertIn("kereta", first["title"].lower())
            self.assertTrue(first["excerpt"])
            self.assertNotIn("musik", str(first))
            self.assertNotIn("cabai", str(first))
            self.assertEqual(second["title"], "Menanam cabai di halaman rumah")
            request["segments"][1]["end"] = 20
            self.assertEqual(
                self.client.post("/api/clip-details", json=request).status_code, 400
            )

    def test_no_track_keeps_optional_details_empty(self):
        with patch("webapp.metadata", return_value={"duration": 30}):
            response = self.client.post("/api/clip-details", json=self.data)
            self.assertEqual(response.json["details"], [{}])

    def test_review_and_export_srt_without_whisper(self):
        self.data.update(
            subtitle=True,
            subtitle_source="srt",
            subtitle_srt="1\n00:00:00,700 --> 00:00:02,120\nTim HW",
        )
        result = self.client.post("/api/transcript", json=self.data).json
        self.assertEqual(result["clips"][0][0]["end"], 1.12)
        self.data["segments"][0]["title"] = "Tim penulis KHW"
        self.data["segments"][0]["caption_edits"] = [
            {"start": 0, "original": "Tim HW", "text": "Tim KHW"}
        ]
        with patch("render.model", side_effect=AssertionError):
            request = self.client.post("/api/clip", json=self.data)
            key = request.json["job_id"]
            job = self.wait(key)
        self.assertEqual(job["status"], "done", job["logs"])
        self.assertEqual(job["title"], "Alpine Sunset")
        self.assertEqual(job["outputs"][0]["title"], "Tim penulis KHW")
        saved = (webapp.CLIPS / key / "clip_1.srt").read_text()
        self.assertIn("Tim KHW", saved)
        self.assertIn("00:00:00,000 --> 00:00:01,120", saved)

    def test_failures(self):
        with patch(
            "webapp.render",
            side_effect=[RuntimeError("failed"), {}, RuntimeError("failed")],
        ):
            first = self.client.post("/api/clip", json=self.data).json
            self.assertEqual(self.wait(first["job_id"])["status"], "error")
            self.data["segments"] *= 2
            second = self.client.post("/api/clip", json=self.data).json
            job = self.wait(second["job_id"])
            self.assertEqual(
                (job["status"], job["success"], job["done"]), ("partial", 1, 2)
            )

    def test_independent_queued_outputs(self):
        keys = [
            self.client.post(
                "/api/clip", json={**self.data, "ratio": ratio, "crop": crop}
            ).json["job_id"]
            for ratio, crop in [("1:1", "blur"), ("9:16", "split_right")]
        ]
        first, second = map(self.wait, keys)
        self.assertNotEqual(*keys)
        self.assertEqual(first["outputs"][0]["height"], 720)
        self.assertEqual(second["outputs"][0]["height"], 1280)
        self.assertAlmostEqual(first["outputs"][0]["duration"], 1.5, places=1)
        webapp.jobs.clear()
        self.assertEqual(len(self.client.get("/api/jobs").json["jobs"]), 2)
        poster = "/clips/" + keys[1] + "/clip_1.mp4/poster.jpg"
        with self.client.get(poster) as resp:
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.mimetype, "image/jpeg")
            self.assertTrue(resp.cache_control.private)
            from PIL import Image

            with Image.open(io.BytesIO(resp.data)) as image:
                self.assertEqual(image.height, 600)
                self.assertGreater(image.height, image.width)
                image.verify()
        self.assertEqual(
            self.client.get(poster.replace(".mp4", ".srt")).status_code, 404
        )
        self.assertEqual(
            self.client.get(poster.replace("clip_1", "clip_2")).status_code, 404
        )
        self.assertEqual(
            self.client.get("/clips/invalid/clip_1.mp4/poster.jpg").status_code, 404
        )
        with self.client.get(
            "/clips/" + keys[0] + "/clip_1.mp4?preview=1",
            headers={"Range": "bytes=0-39"},
        ) as resp:
            self.assertEqual(resp.status_code, 206)
            self.assertEqual(len(resp.data), 40)

    def test_local_file(self):
        data = {
            "settings": json.dumps(
                {"segments": self.data["segments"], "ratio": "original"}
            ),
            "video": (io.BytesIO(DEMO.read_bytes()), "demo.mp4"),
        }
        result = self.client.post(
            "/api/clip", data=data, headers={"X-Clipper": "studio"}
        )
        self.addCleanup(result.request.environ["wsgi.input"].close)
        job = self.wait(result.json["job_id"])
        self.assertEqual(job["outputs"][0]["width"], 1280)
        self.assertFalse(job["outputs"][0]["audio"])


class AudioTests(unittest.TestCase):
    def test_audio_and_burned_captions(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "source.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(DEMO),
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440",
                    "-t",
                    "2",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    str(path),
                ],
                check=True,
            )
            settings = render.Settings(
                normalize=True,
                crop="fit",
                ratio="4:5",
                resolution="1080",
                subtitle=True,
            )
            with patch("render.model") as model:
                model.return_value.transcribe.return_value = (
                    [SimpleNamespace(text="Hello", start=0, end=1)],
                    None,
                )
                result = render.render(
                    path, 0.25, 1.75, settings, path.with_name("out.mp4")
                )
            self.assertTrue(result["audio"])
            self.assertEqual((result["width"], result["height"]), (1080, 1350))
            self.assertIn("Hello", path.with_name("out.srt").read_text())
            self.assertEqual(len(list(Path(temp).iterdir())), 3)
