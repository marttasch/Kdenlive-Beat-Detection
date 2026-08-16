"""Tests for beat_detection.py."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from beat_detection import detect_beats, parse_delta, validate_audio_file, SUPPORTED_FORMATS


FIXTURE_AUDIO = os.path.join(os.path.dirname(__file__), "fixtures", "test_audio", "song.mp3")


class TestValidateAudio(unittest.TestCase):

    def test_supports_known_extensions(self):
        self.assertIn(".wav", SUPPORTED_FORMATS)
        self.assertIn(".mp3", SUPPORTED_FORMATS)
        self.assertIn(".flac", SUPPORTED_FORMATS)

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            validate_audio_file("/no/such/file.mp3")

    def test_unsupported_format(self):
        with self.assertRaises(ValueError):
            validate_audio_file("/no/such.xyz")

    def test_real_fixture_passes(self):
        if os.path.isfile(FIXTURE_AUDIO):
            self.assertTrue(validate_audio_file(FIXTURE_AUDIO))


class TestParseDelta(unittest.TestCase):

    def test_zero(self):
        self.assertEqual(parse_delta("0:00:0").total_seconds(), 0)

    def test_one_hour(self):
        self.assertEqual(parse_delta("1:00:0").total_seconds(), 3600)

    def test_one_second(self):
        self.assertEqual(parse_delta("0:00:1").total_seconds(), 1)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            parse_delta("not a time")


class TestDetectBeats(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(FIXTURE_AUDIO):
            raise unittest.SkipTest(f"No audio fixture at {FIXTURE_AUDIO}")

    def test_returns_three_values(self):
        bpm, beat_times, beat_frames = detect_beats(FIXTURE_AUDIO)
        self.assertIsInstance(bpm, float)
        self.assertIsInstance(beat_times, np.ndarray)
        self.assertIsInstance(beat_frames, np.ndarray)

    def test_bpm_positive(self):
        bpm, _, _ = detect_beats(FIXTURE_AUDIO)
        self.assertGreaterEqual(bpm, 0)

    def test_beat_times_non_negative(self):
        _, beat_times, _ = detect_beats(FIXTURE_AUDIO)
        if len(beat_times) > 0:
            self.assertGreaterEqual(beat_times[0], 0)

    def test_beat_count_consistent(self):
        _, beat_times, beat_frames = detect_beats(FIXTURE_AUDIO)
        self.assertEqual(len(beat_times), len(beat_frames))


if __name__ == "__main__":
    unittest.main()