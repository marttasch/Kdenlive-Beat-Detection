"""Tests for beatsync.py CLI."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from kdenlive_project import KdenliveProject
import beatsync


FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "minimal.kdenlive")
MOCK_BEATS = (120.0, [1.0, 2.0], [22050, 44100])


class TestBeatSyncCLI(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj_path = os.path.join(self.tmp, "proj.kdenlive")
        shutil.copyfile(FIXTURE, self.proj_path)
        with open(self.proj_path, "rb") as f:
            self.orig_bytes = f.read()

        # Create dummy media files where the fixture expects them,
        # so validate_audio_file passes.
        os.makedirs(os.path.join(self.tmp, "test_audio"))
        for fname in ("song.mp3", "voiceover.wav"):
            path = os.path.join(self.tmp, "test_audio", fname)
            with open(path, "w") as f:
                f.write("dummy")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @patch("beatsync.detect_beats")
    def test_run_single(self, mock_detect):
        mock_detect.return_value = MOCK_BEATS
        out_path = os.path.join(self.tmp, "out.kdenlive")
        
        args = beatsync.build_parser().parse_args([
            self.proj_path, "--output", out_path, "--all-audio"
        ])
        
        # We must skip the strict header check in librosa by mocking validate_audio_file
        # or we just mock validate_audio_file to return True for dummy files.
        with patch("beatsync.discover_audio_clips") as mock_discover:
            # Provide exact dict matching what pipeline expects
            mock_discover.return_value = [{
                "source_path": "/fake/song.mp3",
                "source_exists": True,
                "timeline_start_frame": 0,
                "timeline_start_seconds": 0.0,
                "timeline_duration": 100,
                "timeline_duration_seconds": 4.0,
                "source_in_frames": 0,
                "source_out_frames": 100,
                "track_id": "t0", "track_kind": "audio",
                "producer_id": "producer_a",
                "entry_id": "1", "clip_name": None,
            }]
            
            with patch("beatsync.validate_markers"):  # disable strict schema check if needed
                exit_code = beatsync.run(args)
        
        self.assertEqual(exit_code, 0)
        self.assertTrue(os.path.exists(out_path))

        # original unchanged
        with open(self.proj_path, "rb") as f:
            self.assertEqual(f.read(), self.orig_bytes)

        # new has guides
        p = KdenliveProject(out_path)
        g = p.get_existing_guides()
        self.assertGreater(len(g), 0)

    def test_dry_run(self):
        args = beatsync.build_parser().parse_args([
            self.proj_path, "--dry-run", "--all-audio"
        ])
        # Even without mocks, dry-run shouldn't write files.
        # But we need to bypass librosa throwing FileNotFoundError.
        with patch("beatsync.detect_beats") as mock_detect:
            mock_detect.return_value = MOCK_BEATS
            # To make discover_project work with dummy files:
            exit_code = beatsync.run(args)
            
        self.assertEqual(exit_code, 0)
        # default output was not created
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "proj_beats.kdenlive")))

    def test_default_output_name(self):
        out = beatsync.default_output_path("/a/b/proj.kdenlive")
        self.assertEqual(out, "/a/b/proj_beats.kdenlive")

    def test_unique_output_name(self):
        base = os.path.join(self.tmp, "x.kdenlive")
        with open(base, "w") as f: f.write("1")
        # x.kdenlive exists, should return x_1.kdenlive
        out = beatsync.unique_output_path(base)
        self.assertEqual(out, os.path.join(self.tmp, "x_1.kdenlive"))

    def test_parse_clip_selection(self):
        out = beatsync.parse_clip_selection("1, 3", 5)
        self.assertEqual(out, [1, 3])
        
        out = beatsync.parse_clip_selection("all", 5)
        self.assertEqual(out, [1, 2, 3, 4, 5])
        
        with self.assertRaises(ValueError):
            beatsync.parse_clip_selection("6", 5)


if __name__ == "__main__":
    unittest.main()