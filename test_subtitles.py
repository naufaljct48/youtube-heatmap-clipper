from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from render import Settings
from subtitles import write_captions


class SubtitleTests(TestCase):
    def files(self, tokens, **options):
        segments = [
            SimpleNamespace(
                text="speech",
                words=[
                    SimpleNamespace(start=start, end=end, word=word)
                    for start, end, word in tokens
                ],
            )
        ]
        with TemporaryDirectory() as directory:
            work = Path(directory)
            settings = Settings(**options)
            write_captions(work, segments, settings, settings.size, 5)
            return [
                (work / f"captions.{ext}").read_text(encoding="utf-8")
                for ext in ("srt", "ass")
            ]

    def test_highlight_times_and_plain_text(self):
        srt, ass = self.files([(0, 0.45, "Ini"), (0.45, 1, "cerita"), (1, 1.4, "gue")])
        self.assertIn("Ini cerita gue", srt)
        self.assertNotIn("{", srt)
        self.assertIn("Montserrat ExtraBold", ass)
        self.assertEqual(ass.count("Dialogue:"), 3)
        self.assertIn("0:00:00.45,0:00:01.00", ass)
        self.assertIn(r"{\1c&H42E2FF&}cerita", ass)

    def test_two_lines_and_pause(self):
        words = ["Jadi", "biasanya", "kalau", "misalnya", "kita", "ngedit", "sesuatu"]
        tokens = [(i * 0.3, (i + 1) * 0.3, word) for i, word in enumerate(words)]
        srt, ass = self.files(
            [*tokens, (3.1, 3.9, "lanjut.")],
            subtitle_style="clean",
            subtitle_size="large",
        )
        self.assertNotIn("42E2FF", ass)
        cues = srt.strip().split("\n\n")
        self.assertGreaterEqual(len(cues), 3)
        self.assertTrue(all(len(cue.splitlines()) <= 4 for cue in cues))
        self.assertEqual(cues[-1].splitlines()[2], "lanjut.")
        self.assertEqual(
            " ".join(" ".join(cue.splitlines()[2:]) for cue in cues),
            " ".join(words + ["lanjut."]),
        )

    def test_duplicate_times_and_literal_tags(self):
        srt, ass = self.files(
            [(0, 0, "satu"), (0, 1, r"{\b1}dua"), (4, 6, "akhir")], subtitle_style="box"
        )
        self.assertIn(r"satu {\b1}dua", srt)
        self.assertNotIn(r"{\b1}", ass)
        self.assertIn("00:00:05,000", srt)
        self.assertEqual(ass.count("Dialogue:"), 2)

    def test_reject_invalid_options(self):
        for options in ({"subtitle_size": "0"}, {"subtitle_style": "other"}):
            with self.assertRaises(ValueError):
                Settings(**options)
