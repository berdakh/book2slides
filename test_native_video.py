"""Standalone video tests with a local renderer and deterministic narration."""
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image
from pptx import Presentation

from b2s_native_video import export_deck


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class NativeVideo(unittest.TestCase):
    def test_published_previews_export_with_audio_captions_and_transcript(self):
        class Narrator:
            def create(self, text, **options):
                return np.zeros(4800, dtype=np.float32), 24000

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            deck = root/"test.pptx"
            presentation = Presentation()
            scripts = ["First slide explains the concept.", "Second slide gives a check."]
            frames = root/"previews"
            frames.mkdir()
            for i, script in enumerate(scripts, 1):
                slide = presentation.slides.add_slide(presentation.slide_layouts[6])
                slide.notes_slide.notes_text_frame.text = script
                Image.new("RGB", (160, 90), ("red", "blue")[i-1]).save(frames/f"{i:03}.png")
            presentation.save(deck)
            take = root/"take"
            video = export_deck(deck, take, Narrator(), previews=frames)
            report = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                 "-of", "json", str(video)], text=True))
            self.assertEqual({s["codec_type"] for s in report["streams"]},
                             {"video", "audio", "subtitle"})
            self.assertEqual((take/"transcript.txt").read_text(), "\n\n".join(scripts)+"\n")
            self.assertIn("00:00:00,200 --> 00:00:00,400", (take/"captions.srt").read_text())
            with self.assertRaisesRegex(ValueError, "new video output folder"):
                export_deck(deck, take, Narrator(), previews=frames)
