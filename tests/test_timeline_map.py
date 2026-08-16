"""Tests for timeline_map.py: clip discovery and source->timeline mapping."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from kdenlive_project import KdenliveProject
from timeline_map import (
    discover_audio_clips, map_beats_to_timeline, merge_clips_by_source,
    seconds_to_frames, _resolve_resource,
)


FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "minimal.kdenlive")


class TestResolveResource(unittest.TestCase):

    def test_absolute_path(self):
        self.assertEqual(_resolve_resource("/tmp/foo.wav", "/p/x.kdenlive"), "/tmp/foo.wav")

    def test_relative_path(self):
        out = _resolve_resource("audio/x.wav", "/p/proj.kdenlive")
        self.assertTrue(out.endswith("audio/x.wav"))

    def test_file_url(self):
        self.assertEqual(_resolve_resource("file:///tmp/a%20b.wav", "/p/x"), "/tmp/a b.wav")

    def test_url_non_file(self):
        self.assertIsNone(_resolve_resource("http://x/y.wav", "/p/x"))


class TestDiscoverClips(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj_path = os.path.join(self.tmp, "minimal.kdenlive")
        shutil.copyfile(FIXTURE, self.proj_path)
        self.proj = KdenliveProject(self.proj_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_finds_three_clips(self):
        clips = discover_audio_clips(self.proj, self.proj_path)
        self.assertEqual(len(clips), 3)

    def test_all_audio_kind(self):
        clips = discover_audio_clips(self.proj, self.proj_path)
        for c in clips:
            self.assertEqual(c["track_kind"], "audio")

    def test_first_clip_full_clip(self):
        """First clip: song.mp3 in=0..4 at timeline=0."""
        clips = discover_audio_clips(self.proj, self.proj_path)
        c0 = clips[0]
        self.assertIn("song.mp3", c0["source_path"])
        self.assertEqual(c0["source_in_frames"], 0)
        self.assertEqual(c0["source_out_frames"], 100)  # 4s * 25fps = 100
        self.assertEqual(c0["timeline_start_frame"], 0)
        self.assertEqual(c0["timeline_duration"], 101)  # inclusive

    def test_second_clip_trimmed_voiceover(self):
        """Second clip: voiceover.wav trimmed (in=1..2 at timeline=0)."""
        clips = discover_audio_clips(self.proj, self.proj_path)
        c1 = clips[1]
        self.assertIn("voiceover.wav", c1["source_path"])
        self.assertEqual(c1["source_in_frames"], 25)  # 1s
        self.assertEqual(c1["source_out_frames"], 50)  # 2s
        self.assertEqual(c1["timeline_start_frame"], 0)

    def test_third_clip_with_offset_and_blank(self):
        """Third clip: song.mp3 in=0.5..2.0 with 2s blank before it."""
        clips = discover_audio_clips(self.proj, self.proj_path)
        c2 = clips[2]
        self.assertIn("song.mp3", c2["source_path"])
        # 2s blank before = 50 frames
        self.assertEqual(c2["timeline_start_frame"], 50)
        self.assertEqual(c2["source_in_frames"], 12)  # 0.5s

    def test_source_exists_flag(self):
        clips = discover_audio_clips(self.proj, self.proj_path)
        # fixture paths are relative; resolved paths depend on CWD
        # we don't assert True/False — just that field is set
        for c in clips:
            self.assertIsNotNone(c["source_exists"])


class TestMapBeatsToTimeline(unittest.TestCase):

    def setUp(self):
        self.clip_full = {
            "source_in_frames": 0,
            "timeline_start_frame": 0,
            "timeline_duration": 100,
        }
        self.clip_trimmed = {
            "source_in_frames": 25,
            "timeline_start_frame": 100,
            "timeline_duration": 50,
        }

    def test_full_clip_basic(self):
        # 1s = frame 25; clip starts at 0; tl = 25
        out = map_beats_to_timeline([1.0], self.clip_full, 25)
        self.assertEqual(out, [25])

    def test_trimmed_offset(self):
        # Source beat at 2s; source_in=1s (frame 25); tl_start=100
        # tl_frame = 100 + (frame(2s,25)=50) - 25 = 125
        out = map_beats_to_timeline([2.0], self.clip_trimmed, 25)
        self.assertEqual(out, [125])

    def test_beat_before_clip_dropped(self):
        # Source beat at 0.5s; source_in=1s -- not in clip range
        out = map_beats_to_timeline([0.5], self.clip_trimmed, 25)
        self.assertEqual(out, [])

    def test_beat_after_clip_dropped(self):
        # Source beat at 5s; clip ends at source 3s (frame 75)
        clip = {
            "source_in_frames": 25,
            "timeline_start_frame": 0,
            "timeline_duration": 50,
        }
        out = map_beats_to_timeline([5.0], clip, 25)
        self.assertEqual(out, [])

    def test_zero_fps_rejected(self):
        with self.assertRaises(ValueError):
            map_beats_to_timeline([1.0], self.clip_full, 0)


class TestMergeClipsBySource(unittest.TestCase):

    def test_groups_by_path(self):
        clips = [
            {"source_path": "/a.wav", "id": 1},
            {"source_path": "/b.wav", "id": 2},
            {"source_path": "/a.wav", "id": 3},
        ]
        groups = merge_clips_by_source(clips)
        self.assertEqual(len(groups), 2)
        self.assertEqual([k for k, _ in groups], ["/a.wav", "/b.wav"])
        a = next(v for k, v in groups if k == "/a.wav")
        self.assertEqual(len(a), 2)


class TestSecondsToFrames(unittest.TestCase):

    def test_25fps(self):
        self.assertEqual(seconds_to_frames(1.0, 25), 25)

    def test_30fps(self):
        self.assertEqual(seconds_to_frames(1.0, 30), 30)


if __name__ == "__main__":
    unittest.main()