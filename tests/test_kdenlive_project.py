"""Tests for kdenlive_project.py: parse, FPS, markers, safe write."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import filecmp

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from kdenlive_project import (
    KdenliveProject, timecode_to_frames, frames_to_timecode, safe_copy,
    GUIDES_PROP_V11, GUIDES_PROP_V104,
)


FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "minimal.kdenlive")


class TestProjectLoad(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj_path = os.path.join(self.tmp, "minimal.kdenlive")
        shutil.copyfile(FIXTURE, self.proj_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_loads(self):
        p = KdenliveProject(self.proj_path)
        self.assertIsNotNone(p.root)

    def test_root_is_mlt(self):
        p = KdenliveProject(self.proj_path)
        self.assertEqual(p.root.tag, "mlt")

    def test_doc_version_detected(self):
        p = KdenliveProject(self.proj_path)
        self.assertEqual(p.doc_version, "1.1")

    def test_guides_property_name(self):
        p = KdenliveProject(self.proj_path)
        self.assertEqual(p.guides_property_name, GUIDES_PROP_V11)

    def test_invalid_root_raises(self):
        bad = os.path.join(self.tmp, "bad.kdenlive")
        with open(bad, "w") as f:
            f.write("<other><a/></other>")
        with self.assertRaises(ValueError):
            KdenliveProject(bad)


class TestFPS(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj_path = os.path.join(self.tmp, "minimal.kdenlive")
        shutil.copyfile(FIXTURE, self.proj_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fps_detected(self):
        p = KdenliveProject(self.proj_path)
        self.assertEqual(p.fps_num, 25)
        self.assertEqual(p.fps_den, 1)
        self.assertAlmostEqual(p.fps, 25.0)

    def test_main_bin_present(self):
        p = KdenliveProject(self.proj_path)
        self.assertIsNotNone(p.main_bin)
        self.assertEqual(p.main_bin.get("id"), "main_bin")

    def test_active_uuid_detected(self):
        p = KdenliveProject(self.proj_path)
        self.assertEqual(p.active_sequence_uuid, "{bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb}")

    def test_sequence_tractor_found(self):
        p = KdenliveProject(self.proj_path)
        self.assertIsNotNone(p.sequence_tractor)
        self.assertEqual(p.sequence_tractor.get("id"),
                         "{bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb}")


class TestMarkers(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj_path = os.path.join(self.tmp, "minimal.kdenlive")
        shutil.copyfile(FIXTURE, self.proj_path)
        self.project = KdenliveProject(self.proj_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_initial_guides_empty(self):
        g = self.project.get_existing_guides()
        self.assertEqual(g, [])

    def test_set_guides_creates_property(self):
        self.project.set_guides([
            {"pos": 10, "comment": "Beat 0", "type": 0, "duration": 0},
            {"pos": 25, "comment": "Beat 1", "type": 0, "duration": 0},
        ])
        # Property should now be present on sequence tractor
        prop = None
        for p in self.project.sequence_tractor.iter("property"):
            if p.get("name") == GUIDES_PROP_V11:
                prop = p
        self.assertIsNotNone(prop)
        data = json.loads(prop.text)
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["pos"], 10)
        self.assertEqual(data[1]["comment"], "Beat 1")

    def test_set_guides_overwrites(self):
        self.project.set_guides([
            {"pos": 10, "comment": "Beat 0", "type": 0, "duration": 0},
        ])
        self.project.set_guides([
            {"pos": 20, "comment": "X", "type": 0, "duration": 0},
        ])
        data = self.project.get_existing_guides()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["pos"], 20)


class TestTimecode(unittest.TestCase):

    def test_seconds_only(self):
        self.assertEqual(timecode_to_frames("00:00:01.000", 25), 25)

    def test_minutes_seconds(self):
        self.assertEqual(timecode_to_frames("00:01:00.000", 25), 1500)

    def test_zero(self):
        self.assertEqual(timecode_to_frames("00:00:00.000", 25), 0)

    def test_frames_to_timecode_roundtrip(self):
        for f in [0, 25, 125, 1500, 50000]:
            tc = frames_to_timecode(f, 25)
            self.assertEqual(timecode_to_frames(tc, 25), f)


class TestSafeWrite(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj_path = os.path.join(self.tmp, "minimal.kdenlive")
        shutil.copyfile(FIXTURE, self.proj_path)
        # capture original hash
        with open(self.proj_path, "rb") as f:
            self.original_bytes = f.read()
        self.project = KdenliveProject(self.proj_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_does_not_modify_input(self):
        out = os.path.join(self.tmp, "out.kdenlive")
        self.project.set_guides([{"pos": 1, "comment": "X", "type": 0, "duration": 0}])
        self.project.write(out)
        with open(self.proj_path, "rb") as f:
            self.assertEqual(f.read(), self.original_bytes)

    def test_refuses_to_overwrite_self(self):
        with self.assertRaises(RuntimeError):
            self.project.write(self.proj_path)

    def test_output_is_valid_xml(self):
        out = os.path.join(self.tmp, "out.kdenlive")
        self.project.set_guides([{"pos": 1, "comment": "X", "type": 0, "duration": 0}])
        self.project.write(out)
        # Reloading should work
        p2 = KdenliveProject(out)
        self.assertEqual(p2.fps, 25.0)

    def test_output_has_new_marker(self):
        out = os.path.join(self.tmp, "out.kdenlive")
        self.project.set_guides([{"pos": 17, "comment": "Beat A", "type": 0, "duration": 0}])
        self.project.write(out)
        p2 = KdenliveProject(out)
        g = p2.get_existing_guides()
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0]["comment"], "Beat A")


class TestV104Fallback(unittest.TestCase):

    """A doc v1.04 project should write guides into main_bin."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.proj_path = os.path.join(self.tmp, "v104.kdenlive")
        # craft a minimal v1.04 XML
        xml = '''<?xml version='1.0' encoding='utf-8'?>
<mlt LC_NUMERIC="C" producer="main_bin" version="7.7.0">
 <profile frame_rate_num="30" frame_rate_den="1" width="1280" height="720"/>
 <playlist id="main_bin">
  <property name="kdenlive:docproperties.version">1.04</property>
  <property name="kdenlive:docproperties.profile">atsc_720p_30</property>
  <property name="xml_retain">1</property>
 </playlist>
 <tractor id="tractor_main">
  <track producer="black_track"/>
 </tractor>
</mlt>'''
        with open(self.proj_path, "w") as f:
            f.write(xml)
        self.proj = KdenliveProject(self.proj_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_doc_version_104(self):
        self.assertEqual(self.proj.doc_version, "1.04")

    def test_guides_property_name_v104(self):
        self.assertEqual(self.proj.guides_property_name, GUIDES_PROP_V104)

    def test_set_guides_lands_in_main_bin(self):
        self.proj.set_guides([{"pos": 60, "comment": "B", "type": 0, "duration": 0}])
        # Now re-parse and read
        out = os.path.join(self.tmp, "out.kdenlive")
        self.proj.write(out)
        p2 = KdenliveProject(out)
        g = p2.get_existing_guides()
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0]["pos"], 60)


if __name__ == "__main__":
    unittest.main()