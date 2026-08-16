"""Kdenlive .kdenlive project XML parsing and safe writing.

A .kdenlive file is an MLT (MediaLovinToolkit) XML document.

Ground-truth format (verified against Kdenlive 26.04 source code):

    <mlt>
      <profile frame_rate_num="25" frame_rate_den="1" .../>
      <producer id="...">...</producer>      <- media source (audio/video)
      <playlist id="main_bin">...</playlist>  <- bin + project-level properties
      <tractor id="...">                       <- per-track tractor
        <playlist> <entry in="..." out="..."/> </playlist>
      </tractor>
      <tractor id="...">                       <- sequence tractor
        <property name="kdenlive:sequenceproperties.guides">[JSON]</property>
      </tractor>
    </mlt>

The "active sequence" tractor is identified by:
  - main_bin's kdenlive:docproperties.activetimeline (UUID), then
  - tractor whose id matches that UUID and contains kdenlive:sequenceproperties.*

Markers (timeline guides) live as JSON in:
  - doc v1.1:  <tractor id="{UUID}"> -> <property name="kdenlive:sequenceproperties.guides">
  - doc v1.04: <playlist id="main_bin"> -> <property name="kdenlive:docproperties.guides">

We preserve the entire document tree byte-equivalent except for the single
guides property, which we replace.
"""
import json
import os
import re
import shutil
from xml.etree import ElementTree as ET


KDENLIVE_NS = "kdenlive:"
GUIDES_PROP_V11 = "kdenlive:sequenceproperties.guides"
GUIDES_PROP_V104 = "kdenlive:docproperties.guides"


class KdenliveProject:
    """Loaded representation of a .kdenlive project file."""

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.tree = ET.parse(self.path)
        self.root = self.tree.getroot()
        self._validate()
        self.doc_version = self._detect_doc_version()
        self.fps_num, self.fps_den = self._read_fps()
        self.fps = self.fps_num / self.fps_den
        self.main_bin = self._find_main_bin()
        self.active_sequence_uuid = self._read_active_uuid()
        self.sequence_tractor = self._find_sequence_tractor()

    # --- public API ---

    @property
    def guides_property_name(self):
        if self.doc_version == "1.1":
            return GUIDES_PROP_V11
        return GUIDES_PROP_V104

    def get_existing_guides(self):
        """Return existing marker dicts (list of {pos,comment,type,duration})."""
        elt = self._find_guides_property_element()
        if elt is None:
            return []
        raw = (elt.text or "").strip()
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(data, list):
            return []
        return data

    def set_guides(self, markers):
        """Replace the guides JSON with `markers` (list of dicts).

        Creates the property element if absent.
        Does NOT touch any other element.
        """
        parent = self._find_guides_parent()
        prop_name = self.guides_property_name
        elt = self._find_guides_property_element()
        new_text = json.dumps(markers, ensure_ascii=False, separators=(",", ":"))
        if elt is None:
            new_elt = ET.SubElement(parent, "property")
            new_elt.set("name", prop_name)
            new_elt.text = new_text
        else:
            elt.text = new_text
            elt.attrib = {"name": prop_name}

    def get_clip_markers(self, producer_id):
        """Return existing clip marker dicts for a given producer."""
        for producer in self.root.iter():
            if producer.tag in ("producer", "chain") and producer.get("id") == producer_id:
                for prop in producer.iter("property"):
                    if prop.get("name") == "kdenlive:markers":
                        raw = (prop.text or "").strip()
                        if raw:
                            try:
                                data = json.loads(raw)
                                if isinstance(data, list):
                                    return data
                            except json.JSONDecodeError:
                                pass
                return []
        return []

    def set_clip_markers(self, producer_id, markers):
        """Replace the clip markers JSON for a given producer_id."""
        for producer in self.root.iter():
            if producer.tag in ("producer", "chain") and producer.get("id") == producer_id:
                new_text = json.dumps(markers, ensure_ascii=False, separators=(",", ":"))
                found = False
                for prop in producer.iter("property"):
                    if prop.get("name") == "kdenlive:markers":
                        prop.text = new_text
                        found = True
                        break
                if not found:
                    new_elt = ET.SubElement(producer, "property")
                    new_elt.set("name", "kdenlive:markers")
                    new_elt.text = new_text
                return
        """Replace the guides JSON with `markers` (list of dicts).

        Creates the property element if absent.
        Does NOT touch any other element.
        """
        parent = self._find_guides_parent()
        prop_name = self.guides_property_name
        elt = self._find_guides_property_element()
        new_text = json.dumps(markers, ensure_ascii=False, separators=(",", ":"))
        if elt is None:
            new_elt = ET.SubElement(parent, "property")
            new_elt.set("name", prop_name)
            new_elt.text = new_text
        else:
            elt.text = new_text
            elt.attrib = {"name": prop_name}

    def write(self, out_path):
        """Write the (modified) tree to out_path atomically.

        The original file at self.path is NEVER modified.
        """
        out_path = os.path.abspath(out_path)
        if os.path.realpath(out_path) == os.path.realpath(self.path):
            raise RuntimeError(
                "Refusing to overwrite the source project in-place. "
                "Use a different output path."
            )
        tmp = out_path + ".tmp"
        # We do NOT preserve original namespace prefixes; ElementTree writes
        # attributes exactly as stored. Since we only edit .text of one
        # property element, everything else is byte-identical except for the
        # XML declaration / attribute order which Kdenlive normalises anyway.
        ET.ElementTree(self.root).write(tmp, encoding="utf-8", xml_declaration=True)
        os.replace(tmp, out_path)

    # --- internals ---

    def _validate(self):
        if self.root.tag != "mlt":
            raise ValueError(
                f"Not a Kdenlive/MLT project: root element is <{self.root.tag}>, expected <mlt>"
            )

    def _detect_doc_version(self):
        # doc version lives in main_bin's kdenlive:docproperties.version
        for playlist in self.root.iter("playlist"):
            if playlist.get("id") == "main_bin":
                for prop in playlist.iter("property"):
                    if prop.get("name") == "kdenlive:docproperties.version":
                        return (prop.text or "").strip() or "1.04"
        # default to legacy
        return "1.04"

    def _read_fps(self):
        profile = self.root.find("profile")
        if profile is None:
            raise ValueError(
                "Project has no <profile> element; cannot determine FPS. "
                "Project may be malformed."
            )
        num = int(profile.get("frame_rate_num", "0"))
        den = int(profile.get("frame_rate_den", "1") or "1")
        if num <= 0 or den <= 0:
            raise ValueError(
                f"Project has invalid FPS: frame_rate_num={num}, frame_rate_den={den}"
            )
        return num, den

    def _find_main_bin(self):
        for playlist in self.root.iter("playlist"):
            if playlist.get("id") == "main_bin":
                return playlist
        raise ValueError("Project has no <playlist id='main_bin'>; cannot find project metadata.")

    def _read_active_uuid(self):
        if self.doc_version != "1.1":
            return None
        for prop in self.main_bin.iter("property"):
            if prop.get("name") == "kdenlive:docproperties.activetimeline":
                raw = (prop.text or "").strip()
                # Could be a single UUID or "uuid1;uuid2;...". The first one
                # is the active timeline.
                return raw.split(";", 1)[0].strip() if raw else None
        return None

    def _find_sequence_tractor(self):
        if self.doc_version != "1.1":
            return None
        if not self.active_sequence_uuid:
            return None
            
        uuid = self.active_sequence_uuid
        
        for tractor in self.root.iter("tractor"):
            # Check id directly just in case some versions do <tractor id="{UUID}">
            if tractor.get("id") == uuid:
                return tractor
                
            # Usually Kdenlive sets <property name="kdenlive:uuid">{UUID}</property>
            for prop in tractor.iter("property"):
                if prop.get("name") == "kdenlive:uuid" and (prop.text or "").strip() == uuid:
                    return tractor
                    
        return None

    def _find_guides_parent(self):
        if self.doc_version == "1.1" and self.sequence_tractor is not None:
            return self.sequence_tractor
        return self.main_bin

    def _find_guides_property_element(self):
        parent = self._find_guides_parent()
        if parent is None:
            return None
        prop_name = self.guides_property_name
        for prop in parent.iter("property"):
            if prop.get("name") == prop_name:
                return prop
        return None


def _timecode_to_frames(tc, fps):
    """Convert 'HH:MM:SS.fff' timecode string to frames.

    Robust to missing fields. Returns float.
    """
    if not tc:
        return 0.0
    m = re.match(r"(?:(\d+):)?(?:(\d+):)?(\d+)(?:\.(\d+))?", str(tc))
    if not m:
        return 0.0
    h = int(m.group(1) or 0)
    mi = int(m.group(2) or 0)
    s = int(m.group(3) or 0)
    frac = float("0." + m.group(4)) if m.group(4) else 0.0
    total_seconds = h * 3600 + mi * 60 + s + frac
    return total_seconds * fps


def timecode_to_frames(tc, fps):
    """Public: convert timecode string to integer frames at fps."""
    return int(round(_timecode_to_frames(tc, fps)))


def frames_to_timecode(frames, fps):
    """Convert frame count to 'HH:MM:SS.fff' timecode."""
    total_seconds = frames / fps if fps > 0 else 0.0
    h = int(total_seconds // 3600)
    m = int((total_seconds % 3600) // 60)
    s = int(total_seconds % 60)
    frac = total_seconds - int(total_seconds)
    return f"{h:02d}:{m:02d}:{s:02d}.{int(round(frac * 1000)):03d}"


def safe_copy(src, dst):
    """Copy src -> dst. Raises if dst already exists."""
    if os.path.exists(dst):
        raise FileExistsError(
            f"Output file already exists: {dst}\n"
            f"Remove it first or pass a different --output."
        )
    shutil.copyfile(src, dst)