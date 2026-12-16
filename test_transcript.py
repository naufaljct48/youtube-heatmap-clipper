import unittest
from pathlib import Path
from unittest.mock import patch

from render import Settings, transcribe
from transcript import (
    Track,
    apply_edits,
    parse_json3,
    parse_srt,
    review_rows,
    source_track,
    trim,
)

SRT = """1
00:00:00,600 --> 00:00:01,800
<i>Tim</i> writer

2
00:00:01,800 --> 00:00:03,400
KHW 400
"""


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        self.info = {
            "id": "6-AvdqsE_lE",
            "manual_captions": ["en"],
            "original_captions": ["id-orig"],
        }
        self.settings = Settings(subtitle=True)
        self.timed = Track(
            "ASR",
            parse_json3(
                {
                    "events": [
                        {
                            "tStartMs": 1000,
                            "dDurationMs": 4200,
                            "segs": [
                                {"utf8": "Satu"},
                                {"utf8": " dua", "tOffsetMs": 450},
                            ],
                        },
                        {"tStartMs": 1890, "segs": [{"utf8": "\n"}]},
                        {
                            "tStartMs": 1900,
                            "dDurationMs": 1000,
                            "segs": [{"utf8": "Tiga"}],
                        },
                    ]
                },
                True,
            ),
        )

    def test_manual_priority_and_auto_original_only(self):
        with patch("transcript.download_track", return_value=self.timed) as download:
            self.assertIs(source_track(self.info, self.settings), self.timed)
            self.assertEqual(download.call_args.args[1:3], ("id-orig", True))
            self.info["manual_captions"].append("id")
            source_track(self.info, self.settings)
            self.assertEqual(download.call_args.args[1:3], ("id", False))
            download.reset_mock()
            source_track(self.info, Settings(subtitle=True, subtitle_source="whisper"))
            download.assert_not_called()

    def test_failure_modes(self):
        with patch("transcript.download_track", side_effect=RuntimeError("offline")):
            self.assertIsNone(source_track(self.info, self.settings))
            with self.assertRaises(ValueError):
                source_track(
                    self.info, Settings(subtitle=True, subtitle_source="youtube")
                )
            with self.assertRaises(ValueError):
                source_track(self.info, self.settings, required=True)

    def test_trim_drops_rolling_overlaps_and_uses_clip_clock(self):
        a, b = self.timed.cues
        self.assertEqual(a.end, b.start)
        clip = trim(self.timed, 1.45, 2.0)
        self.assertEqual(len(clip.cues), 1)
        self.assertEqual(clip.cues[0].text, "dua")
        self.assertAlmostEqual(clip.cues[0].start, 0)
        self.assertAlmostEqual(clip.cues[0].end, 0.45)

    def test_edits_retain_only_real_timings_and_reject_stale_text(self):
        rows = [dict(r, original=r["text"]) for r in review_rows(self.timed)]
        rows[0]["text"] = "Tim KHW"
        rows[1]["text"] = ""
        updated = apply_edits(self.timed, rows)
        self.assertEqual(len(updated.cues), 1)
        self.assertEqual(updated.cues[0].words[1].word, "KHW")
        self.assertEqual(updated.cues[0].words[1].start, 1.45)
        rows[0]["text"] = "Tim pencari KHW"
        self.assertFalse(apply_edits(self.timed, rows).cues[0].words)
        rows[0]["original"] = "other source"
        with self.assertRaises(ValueError):
            apply_edits(self.timed, rows)

    def test_srt_timeline_and_validation(self):
        track = parse_srt("\ufeff" + SRT.replace("\n", "\r\n"))
        self.assertEqual([c.text for c in track.cues], ["Tim writer", "KHW 400"])
        self.assertEqual(
            review_rows(trim(track, 1, 2))[-1],
            {"start": 0.8, "end": 1.0, "text": "KHW 400"},
        )
        for bad in ["", "broken", SRT.replace("03,400", "01,000"), SRT + SRT]:
            with self.assertRaises(ValueError):
                parse_srt(bad)

    def test_whisper_vocabulary(self):
        with patch("render.model") as model:
            model.return_value.transcribe.return_value = ([], None)
            transcribe(Path("."), Settings(vocabulary="KHW, Wawak"), lambda stage: None)
            config = model.return_value.transcribe.call_args.kwargs
            self.assertTrue(config["word_timestamps"])
            self.assertEqual(config["initial_prompt"], "KHW, Wawak")
            self.assertFalse(config["condition_on_previous_text"])
