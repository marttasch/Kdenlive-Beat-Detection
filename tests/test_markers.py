"""Tests for kdenlive_markers.py: generation, dedup, merge."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from kdenlive_markers import (
    make_beat_markers, dedup_markers, merge_markers, serialize_markers, validate_markers
)


class TestMarkerGeneration(unittest.TestCase):

    def test_make_beat_markers(self):
        m = make_beat_markers([10, 20])
        self.assertEqual(len(m), 2)
        self.assertEqual(m[0]["pos"], 10)
        self.assertEqual(m[0]["comment"], "Beat 0")
        self.assertEqual(m[0]["duration"], 0)
        self.assertEqual(m[0]["type"], 0)
        self.assertEqual(m[1]["pos"], 20)
        self.assertEqual(m[1]["comment"], "Beat 1")

    def test_category_type(self):
        m = make_beat_markers([0], type_id=4)
        self.assertEqual(m[0]["type"], 4)


class TestMarkerDedup(unittest.TestCase):

    def test_exact_duplicates_removed(self):
        m = [{"pos": 10}, {"pos": 10}, {"pos": 10}, {"pos": 20}]
        out = dedup_markers(m, tolerance_frames=1)
        self.assertEqual(len(out), 2)
        self.assertEqual([x["pos"] for x in out], [10, 20])

    def test_within_tolerance(self):
        m = [{"pos": 10}, {"pos": 11}, {"pos": 20}]
        # bucket = pos // tolerance
        # tolerance=2: 10//2=5, 11//2=5
        out = dedup_markers(m, tolerance_frames=2)
        self.assertEqual(len(out), 2)
        self.assertEqual([x["pos"] for x in out], [10, 20])


class TestMarkerMerge(unittest.TestCase):

    def test_append_distinct(self):
        e = [{"pos": 10, "comment": "A"}]
        n = [{"pos": 20, "comment": "B"}]
        out = merge_markers(e, n)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["pos"], 10)
        self.assertEqual(out[1]["pos"], 20)

    def test_existing_preserved_over_new(self):
        e = [{"pos": 10, "comment": "Keep Me"}]
        n = [{"pos": 10, "comment": "Drop Me"}]
        out = merge_markers(e, n)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["comment"], "Keep Me")


class TestMarkerValidation(unittest.TestCase):

    def test_valid(self):
        self.assertTrue(validate_markers([
            {"pos": 0, "comment": "A", "type": 0, "duration": 0}
        ], 25))

    def test_missing_pos(self):
        with self.assertRaises(ValueError):
            validate_markers([{"comment": "A", "type": 0, "duration": 0}], 25)

    def test_invalid_type(self):
        with self.assertRaises(ValueError):
            validate_markers([{"pos": 0, "comment": "A", "type": -1, "duration": 0}], 25)
        with self.assertRaises(ValueError):
            validate_markers([{"pos": 0, "comment": "A", "type": 9, "duration": 0}], 25)


if __name__ == "__main__":
    unittest.main()